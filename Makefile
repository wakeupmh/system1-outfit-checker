SHELL := bash
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help

TF     := terraform -chdir=infra
IMAGES := infra/images.auto.tfvars

# Reads a value from tfvars or state without needing a full apply first.
tfval = echo '$(1)' | $(TF) console | tr -d '"'
# Preflight for targets that read from the S3 state backend before terraform output fails cryptically.
define aws_preflight
	@if [ -f infra/backend_override.tf ] && ! aws sts get-caller-identity >/dev/null 2>&1; then \
		echo "AWS credentials failed for S3 state backend (infra/backend_override.tf exists). Set AWS_PROFILE=<profile> or export AWS credentials." >&2; \
		exit 1; \
	fi
endef
# Content hash of a directory, so an unchanged directory is not rebuilt or redeployed.
dirhash = find $(1) -type f ! -path '*/__pycache__/*' -print0 | LC_ALL=C sort -z | xargs -0 cksum | cksum | cut -d' ' -f1

DECIDER_BASE ?=
# Set to share state between laptops and CI: an S3 bucket from infra/bootstrap.
TF_STATE_BUCKET ?=
TF_STATE_REGION ?= us-east-1
TF_STATE_KEY    ?= outfit-checker/terraform.tfstate
TF_LOCAL_STATE  ?=

.PHONY: help config up down init repos images decider-image decider-image-cloud stylist-image apply web warm sleep status plan plan-offline fmt validate

help:
	@echo "make up | down | warm | sleep | status | plan | plan-offline | fmt | validate | decider-image-cloud"

# Settings come from infra/terraform.tfvars, or from TF_VAR_* env vars as in CI.
config:
	@if [ ! -f infra/terraform.tfvars ] && [ -z "$${TF_VAR_gcp_project:-}" ]; then \
		echo "Copy infra/terraform.tfvars.example to infra/terraform.tfvars and fill it in." >&2; exit 1; fi

up: config init repos images apply web

# With TF_STATE_BUCKET set, state lives in S3 (shared with CI); otherwise in a local file.
init:
	if [ -n "$(TF_STATE_BUCKET)" ]; then \
		printf 'terraform {\n  backend "s3" {\n    bucket       = "%s"\n    key          = "%s"\n    region       = "%s"\n    use_lockfile = true\n  }\n}\n' \
			"$(TF_STATE_BUCKET)" "$(TF_STATE_KEY)" "$(TF_STATE_REGION)" > infra/backend_override.tf; \
	elif [ -f infra/backend_override.tf ] && [ "$(TF_LOCAL_STATE)" != "1" ]; then \
		echo "infra/backend_override.tf exists but TF_STATE_BUCKET is unset; export TF_STATE_BUCKET or pass TF_LOCAL_STATE=1 to switch to local state." >&2; exit 1; \
	else rm -f infra/backend_override.tf; fi
	$(TF) init -input=false -reconfigure

# What has to exist before an image is pushed: the two registries, and the account Cloud Build builds as.
repos:
	@state=$$($(TF) state list 2>/dev/null || true); \
	if grep -qx 'aws_ecr_repository.decider' <<<"$$state" \
		&& grep -qx 'google_artifact_registry_repository.stylist' <<<"$$state" \
		&& grep -qx 'google_service_account.cloudbuild' <<<"$$state" \
		&& grep -qx 'google_project_iam_member.cloudbuild' <<<"$$state"; then \
		echo "registries already in state, skipping targeted apply"; \
	else \
		$(TF) apply -input=false -auto-approve \
			-target=aws_ecr_repository.decider \
			-target=google_artifact_registry_repository.stylist \
			-target=google_service_account.cloudbuild \
			-target=google_project_iam_member.cloudbuild; \
	fi

images: decider-image stylist-image
	decider_tag=$$($(call dirhash,decider)); \
	stylist_tag=$$($(call dirhash,stylist)); \
	stylist_repo=$$($(TF) output -raw stylist_repo_url); \
	printf 'decider_image_tag = "%s"\nstylist_image     = "%s/stylist:%s"\n' \
		"$$decider_tag" "$$stylist_repo" "$$stylist_tag" > $(IMAGES)

# BUILDX_NO_DEFAULT_ATTESTATIONS=1 prevents Docker Buildx from emitting an OCI image index
# (application/vnd.oci.image.index.v1+json), which SageMaker rejects.
decider-image:
	if [ "$$($(call tfval,var.enable_gpu))" != true ]; then echo "enable_gpu is false, skipping the decider image"; exit 0; fi; \
	tag=$$($(call dirhash,decider)); \
	repo=$$($(TF) output -raw ecr_repo_url); \
	region=$$($(call tfval,var.aws_region)); \
	if aws ecr describe-images --region "$$region" --repository-name "$${repo#*/}" --image-ids imageTag="$$tag" >/dev/null 2>&1; then \
		echo "decider:$$tag is already in ECR"; \
	else \
		aws ecr get-login-password --region "$$region" | docker login --username AWS --password-stdin "$${repo%%/*}"; \
		BUILDX_NO_DEFAULT_ATTESTATIONS=1 docker build --platform linux/amd64 $(if $(DECIDER_BASE),--build-arg BASE=$(DECIDER_BASE)) -t "$$repo:$$tag" decider; \
		docker push "$$repo:$$tag"; \
	fi

# The decider image built on CodeBuild, for a laptop without the disk for a 13 GB image. It builds the commit
# the tree is on, under the tag images computes from the same files, so commit and push decider/ first.
decider-image-cloud:
	tag=$$($(call dirhash,decider)); \
	repo=$$($(TF) output -raw ecr_repo_url); \
	region=$$($(call tfval,var.aws_region)); \
	project="$$($(call tfval,var.name))-decider-builder"; \
	if [ -n "$$(git status --porcelain -- decider)" ]; then echo "commit decider/ first: the build fetches the commit, not the tree" >&2; exit 1; fi; \
	if aws ecr describe-images --region "$$region" --repository-name "$${repo#*/}" --image-ids imageTag="$$tag" >/dev/null 2>&1; then \
		echo "decider:$$tag is already in ECR"; \
	else \
		id=$$(aws codebuild start-build --region "$$region" --project-name "$$project" \
			--environment-variables-override name=IMAGE_TAG,value=$$tag name=SOURCE_COMMIT,value=$$(git rev-parse HEAD) \
			$$( [ -n "$(DECIDER_BASE)" ] && echo "name=DECIDER_BASE,value=$(DECIDER_BASE)" ) \
			--query build.id --output text); \
		echo "CodeBuild build $$id"; \
		for _ in $$(seq 1 720); do \
			status=$$(aws codebuild batch-get-builds --region "$$region" --ids "$$id" --query 'builds[0].buildStatus' --output text); \
			case "$$status" in SUCCEEDED|FAILED|FAULT|STOPPED|TIMED_OUT) break;; esac; sleep 5; \
		done; \
		echo "CodeBuild: $$status"; \
		if [ "$$status" != SUCCEEDED ]; then \
			stream=$$(aws codebuild batch-get-builds --region "$$region" --ids "$$id" --query 'builds[0].logs.deepLink' --output text \
				| sed -E 's/\$$/%/g; s#.*log-events/##' | python3 -c 'import sys, urllib.parse; print(urllib.parse.unquote(urllib.parse.unquote(sys.stdin.read().strip())))'); \
			aws logs get-log-events --region "$$region" --log-group-name "/aws/codebuild/$$project" --log-stream-name "$$stream" \
				--query 'events[-40:].message' --output text | sed 's/^/  /'; \
			exit 1; \
		fi; \
	fi

stylist-image:
	tag=$$($(call dirhash,stylist)); \
	image=$$($(TF) output -raw stylist_repo_url)/stylist:$$tag; \
	project=$$($(call tfval,var.gcp_project)); \
	builder=$$($(TF) output -raw cloudbuild_service_account); \
	if gcloud artifacts docker images describe "$$image" --project "$$project" >/dev/null 2>&1; then \
		echo "$$image is already in Artifact Registry"; \
	else \
		gcloud builds submit stylist --tag "$$image" --project "$$project" --service-account "projects/$$project/serviceAccounts/$$builder" --quiet; \
	fi

apply:
	@replace=""; \
	state=$$($(TF) state list 2>/dev/null || true); \
	if echo "$$state" | grep -qxF 'aws_sagemaker_endpoint.decider[0]' && ! echo "$$state" | grep -qxF 'aws_sagemaker_inference_component.decider[0]'; then \
		endpoint="$$($(call tfval,var.name))-decider"; \
		region="$$($(call tfval,var.aws_region))"; \
		count=$$(aws sagemaker describe-endpoint --region "$$region" --endpoint-name "$$endpoint" --query 'ProductionVariants[0].CurrentInstanceCount' --output text 2>/dev/null || echo ""); \
		if [ "$$count" = "0" ]; then \
			echo "Endpoint $$endpoint has 0 instances and inference component is absent; replacing endpoint so it boots with 1 instance."; \
			replace="-replace=aws_sagemaker_endpoint.decider[0]"; \
		fi; \
	elif echo "$$state" | grep -qxF 'aws_sagemaker_inference_component.decider[0]'; then \
		ic="$$($(call tfval,var.name))-decider"; \
		region="$$($(call tfval,var.aws_region))"; \
		desired_tag=$$($(call dirhash,decider)); \
		desc=$$(aws sagemaker describe-inference-component --region "$$region" --inference-component-name "$$ic" --output json 2>/dev/null || true); \
		if [ -n "$$desc" ]; then \
			read -r cur_count spec_image < <(printf '%s' "$$desc" | python3 -c 'import json,sys; d=json.load(sys.stdin); rc=d.get("RuntimeConfig",{}); c=rc.get("CurrentCopyCount"); print(c if c is not None else "", d.get("Specification",{}).get("Container",{}).get("DeployedImage",{}).get("SpecifiedImage") or "")'); \
			if [ "$$cur_count" = "0" ] && [ -n "$${spec_image:-}" ] && [[ "$$spec_image" != *":$$desired_tag" ]]; then \
				echo "Inference component $$ic is asleep (CurrentCopyCount=0) and image tag changed; waking 0 -> 1 before updating container image."; \
				aws sagemaker update-inference-component-runtime-config --region "$$region" --inference-component-name "$$ic" --desired-runtime-config CopyCount=1; \
				woke=""; \
				for _ in $$(seq 1 60); do \
					sleep 10; \
					poll=$$(aws sagemaker describe-inference-component --region "$$region" --inference-component-name "$$ic" --output json); \
					read -r ic_status cur_count desired_count failure_reason < <(printf '%s' "$$poll" | python3 -c 'import json,sys; d=json.load(sys.stdin); rc=d.get("RuntimeConfig",{}); c=rc.get("CurrentCopyCount"); dc=rc.get("DesiredCopyCount"); print(d.get("InferenceComponentStatus") or "unknown", c if c is not None else 0, dc if dc is not None else 0, (d.get("FailureReason") or "").replace("\n"," "))'); \
					if [ "$$ic_status" = "InService" ] && [ "$$cur_count" -ge 1 ]; then \
						woke=1; \
						break; \
					elif [ "$$ic_status" = "Failed" ] || { [ "$$ic_status" = "InService" ] && [ "$$cur_count" = "0" ] && [ "$$desired_count" = "0" ]; }; then \
						echo "Failed to wake $$ic (status=$$ic_status, CurrentCopyCount=$$cur_count, DesiredCopyCount=$$desired_count): $${failure_reason:-unknown}" >&2; \
						exit 1; \
					fi; \
				done; \
				if [ -z "$$woke" ]; then \
					echo "Timed out waiting for $$ic to wake (last status=$${ic_status:-unknown}, CurrentCopyCount=$${cur_count:-unknown})" >&2; \
					exit 1; \
				fi; \
			fi; \
		fi; \
	fi; \
	$(TF) apply -input=false -auto-approve $$replace

web:
	printf 'window.OUTFIT_CONFIG = {frontdoorUrl: %s, stylistUrl: %s, demoKey: %s};\n' \
		"$$($(TF) output -json frontdoor_url)" "$$($(TF) output -json stylist_url)" "$$($(TF) output -json demo_key)" > web/config.js
	printf '{"hosting": {"site": %s, "public": "web", "ignore": ["**/.*"]}}\n' "$$($(TF) output -json hosting_site_id)" > firebase.json
	firebase deploy --only hosting --non-interactive --project "$$($(call tfval,var.gcp_project))"
	@echo "Open $$($(TF) output -raw hosting_url)"

down: config init
	$(TF) destroy -input=false -auto-approve
	rm -f web/config.js firebase.json

warm sleep:
	$(aws_preflight)
	@out=$$($(TF) output -json); \
	read -r frontdoor_url stylist_url admin_key < <(printf '%s' "$$out" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["frontdoor_url"]["value"], d["stylist_url"]["value"], d["admin_key"]["value"])'); \
	resp=$$(curl -sS -X POST -w '\n%{http_code}' -H "x-admin-key: $$admin_key" "$$frontdoor_url/$@"); \
	code=$${resp##*$$'\n'}; body=$${resp%$$'\n'*}; \
	printf '%s %s\n' "$$body" "$$code"; \
	[ "$$code" -lt 400 ] || exit 1; \
	if [ "$@" = warm ]; then \
		resp=$$(curl -sS -m 60 -w '\n%{http_code} %{time_total}' "$$stylist_url/health"); \
		meta=$${resp##*$$'\n'}; body=$${resp%$$'\n'*}; \
		code=$${meta%% *}; total=$${meta#* }; \
		printf 'stylist %s %s in %ss\n' "$$body" "$$code" "$$total"; \
		[ "$$code" -lt 400 ] || exit 1; \
	fi

status:
	$(aws_preflight)
	@out=$$($(TF) output -json); \
	read -r frontdoor_url demo_key < <(printf '%s' "$$out" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["frontdoor_url"]["value"], d["demo_key"]["value"])'); \
	resp=$$(curl -sS -w '\n%{http_code}' -H "x-demo-key: $$demo_key" "$$frontdoor_url/status"); \
	code=$${resp##*$$'\n'}; body=$${resp%$$'\n'*}; \
	printf '%s %s\n' "$$body" "$$code"; \
	[ "$$code" -lt 400 ] || exit 1

plan: config init
	$(TF) plan -input=false

plan-offline:
	infra/plan-offline.sh

fmt:
	$(TF) fmt -recursive

validate:
	$(TF) fmt -check -recursive
	$(TF) init -input=false -backend=false
	$(TF) validate
