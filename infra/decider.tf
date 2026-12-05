resource "aws_ecr_repository" "decider" {
  name                 = "${var.name}-decider"
  force_delete         = true
  image_tag_mutability = "MUTABLE"
}

resource "aws_ecr_lifecycle_policy" "decider" {
  repository = aws_ecr_repository.decider.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 3 images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 3
      }
      action = { type = "expire" }
    }]
  })
}

data "aws_iam_policy_document" "sagemaker_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["sagemaker.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "sagemaker" {
  count              = var.enable_gpu ? 1 : 0
  name               = "${var.name}-sagemaker"
  assume_role_policy = data.aws_iam_policy_document.sagemaker_assume.json
}

data "aws_iam_policy_document" "sagemaker" {
  statement {
    actions   = ["ecr:GetAuthorizationToken", "cloudwatch:PutMetricData"]
    resources = ["*"]
  }
  statement {
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
    resources = [aws_ecr_repository.decider.arn]
  }
  statement {
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
      "logs:DescribeLogStreams",
    ]
    resources = ["arn:aws:logs:*:*:log-group:/aws/sagemaker/*"]
  }
}

resource "aws_iam_role_policy" "sagemaker" {
  count  = var.enable_gpu ? 1 : 0
  role   = aws_iam_role.sagemaker[0].id
  policy = data.aws_iam_policy_document.sagemaker.json
}

resource "aws_sagemaker_endpoint_configuration" "decider" {
  count              = var.enable_gpu ? 1 : 0
  name_prefix        = "${var.name}-decider-"
  execution_role_arn = aws_iam_role.sagemaker[0].arn

  production_variants {
    variant_name           = "AllTraffic"
    instance_type          = var.instance_type
    initial_instance_count = 1
    inference_ami_version  = "al2023-ami-sagemaker-inference-gpu-4-1"

    managed_instance_scaling {
      status             = "ENABLED"
      min_instance_count = 0
      max_instance_count = 1
    }

    routing_config {
      routing_strategy = "LEAST_OUTSTANDING_REQUESTS"
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_sagemaker_endpoint" "decider" {
  count                = var.enable_gpu ? 1 : 0
  name                 = "${var.name}-decider"
  endpoint_config_name = aws_sagemaker_endpoint_configuration.decider[0].name
}

resource "aws_sagemaker_inference_component" "decider" {
  count         = var.enable_gpu ? 1 : 0
  name          = "${var.name}-decider"
  endpoint_name = aws_sagemaker_endpoint.decider[0].name
  variant_name  = "AllTraffic"

  specification {
    container {
      image = "${aws_ecr_repository.decider.repository_url}:${var.decider_image_tag}"
      environment = {
        DECIDER_MODEL = var.decider_model
      }
    }

    compute_resource_requirements {
      number_of_accelerator_devices_required = 1
      min_memory_required_in_mb              = var.decider_memory_mb
    }

    startup_parameters {
      container_startup_health_check_timeout_in_seconds = 900
    }
  }

  runtime_config {
    copy_count = 1
  }

  lifecycle {
    ignore_changes = [runtime_config[0].copy_count]
  }

  depends_on = [aws_iam_role_policy.sagemaker]
}

resource "aws_appautoscaling_target" "decider" {
  count              = var.enable_gpu ? 1 : 0
  service_namespace  = "sagemaker"
  resource_id        = "inference-component/${aws_sagemaker_inference_component.decider[0].name}"
  scalable_dimension = "sagemaker:inference-component:DesiredCopyCount"
  min_capacity       = 0
  max_capacity       = 1
}

# Safety net: scales the GPU back to 0 after 60 consecutive minutes of zero invocations.
# Uses StepScaling (fires only on OK -> ALARM transition) instead of TargetTrackingScaling,
# whose AlarmLow stays in ALARM while cold and killed the GPU ~85s after manual `make warm`.
resource "aws_appautoscaling_policy" "decider_idle_sleep" {
  count              = var.enable_gpu ? 1 : 0
  name               = "${var.name}-decider-idle-sleep"
  policy_type        = "StepScaling"
  service_namespace  = aws_appautoscaling_target.decider[0].service_namespace
  resource_id        = aws_appautoscaling_target.decider[0].resource_id
  scalable_dimension = aws_appautoscaling_target.decider[0].scalable_dimension

  step_scaling_policy_configuration {
    adjustment_type         = "ExactCapacity"
    cooldown                = 300
    metric_aggregation_type = "Maximum"

    step_adjustment {
      metric_interval_upper_bound = 0
      scaling_adjustment          = 0
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "decider_idle" {
  count               = var.enable_gpu ? 1 : 0
  alarm_name          = "${var.name}-decider-idle-60m"
  alarm_description   = "Scale outfit-decider to 0 copies after 60 minutes with no invocations."
  namespace           = "AWS/SageMaker"
  metric_name         = "Invocations"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 12
  threshold           = 0
  comparison_operator = "LessThanOrEqualToThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_appautoscaling_policy.decider_idle_sleep[0].arn]

  dimensions = {
    InferenceComponentName = aws_sagemaker_inference_component.decider[0].name
  }
}

# Builds the decider image on AWS, for a laptop without the disk for one. The base image is 4.45 GB to download
# and 12.9 GB once unpacked, and Podman keeps both until the push. make decider-image-cloud starts a build of
# the current commit under the tag that make up computes from the same files.
resource "aws_iam_role" "decider_builder" {
  count = var.enable_cloud_builder ? 1 : 0
  name  = "${var.name}-decider-builder"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "codebuild.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "decider_builder" {
  count = var.enable_cloud_builder ? 1 : 0
  name  = "${var.name}-decider-builder"
  role  = aws_iam_role.decider_builder[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:CompleteLayerUpload",
          "ecr:GetDownloadUrlForLayer",
          "ecr:InitiateLayerUpload",
          "ecr:PutImage",
          "ecr:UploadLayerPart",
        ]
        Resource = aws_ecr_repository.decider.arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.decider_builder[0].arn}:*"
      },
    ]
  })
}

resource "aws_cloudwatch_log_group" "decider_builder" {
  count             = var.enable_cloud_builder ? 1 : 0
  name              = "/aws/codebuild/${var.name}-decider-builder"
  retention_in_days = var.log_retention_days
}

resource "aws_codebuild_project" "decider_builder" {
  count         = var.enable_cloud_builder ? 1 : 0
  name          = "${var.name}-decider-builder"
  service_role  = aws_iam_role.decider_builder[0].arn
  build_timeout = 60

  artifacts {
    type = "NO_ARTIFACTS"
  }

  source {
    type      = "NO_SOURCE"
    buildspec = file("${path.module}/decider-buildspec.yml")
  }

  environment {
    compute_type    = "BUILD_GENERAL1_MEDIUM"
    image           = "aws/codebuild/amazonlinux2-x86_64-standard:5.0"
    type            = "LINUX_CONTAINER"
    privileged_mode = true

    environment_variable {
      name  = "REPO_URL"
      value = aws_ecr_repository.decider.repository_url
    }
    environment_variable {
      name  = "SOURCE_URL"
      value = var.repo_url
    }
  }

  logs_config {
    cloudwatch_logs {
      group_name  = aws_cloudwatch_log_group.decider_builder[0].name
      stream_name = "build"
    }
  }

  depends_on = [aws_iam_role_policy.decider_builder]
}
