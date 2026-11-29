# `infra/` — Multi-Cloud Scale-to-Zero Terraform

**In one sentence:** Declarative Terraform that deploys the GPU decider + Lambda front door on **AWS (`us-east-1`)** and the Gemini stylist + Firebase Hosting on **Google Cloud (`us-central1` + Global)**, with keyless CI/CD bootstrap in `infra/bootstrap/`.

## The Core Idea: Pay $0 When Nobody Is Watching

An `ml.g6.xlarge` (NVIDIA L4, 24 GB VRAM) costs ~$1.13/h while warm. Everything in `infra/` is engineered so the stack sits at **0 running instances ($0 compute)** between rehearsals and the talk:

- **AWS SageMaker Managed Instance Scaling (`0 ↔ 1`)** + **Application Auto Scaling** (`DesiredCopyCount 0 ↔ 1`, 10-minute `scale_in_cooldown`).
- **Google Cloud Run (`0 ↔ 1`)** + **Firebase Hosting** (free tier).
- **Keyless GitHub Actions (`infra/bootstrap/`):** creates an S3 state bucket, an AWS OIDC role (`outfit-github-deploy`), and a GCP Workload Identity Federation pool so CI deploys on merge to `main` with **zero long-lived cloud keys** stored in GitHub.

## File Map

- `decider.tf` — ECR repo, SageMaker IAM role, `ml.g6.xlarge` endpoint configuration + endpoint, Inference Component (`decider_memory_mb = 128`), Application Auto Scaling, and optional CodeBuild project (`decider-buildspec.yml`).
- `frontdoor.tf` — Archives `frontdoor/` into a zip, deploys Python 3.13 ARM64 Lambda + Function URL + CORS.
- `stylist.tf` — Enables GCP APIs (starting with `cloudresourcemanager`), creates `outfit-cloudbuild` SA, Artifact Registry, Secret Manager (`GEMINI_API_KEY`), Cloud Run service, and Firebase Hosting site.
- `locals.tf`, `variables.tf`, `outputs.tf`, `providers.tf`, `versions.tf` — Shared naming, keys (`random_password`), and provider pins (`terraform >= 1.10` for S3 `use_lockfile`).
- `plan-offline.sh` — Runs `terraform plan` in CI against mock providers with zero cloud credentials.
- `bootstrap/` — One-time admin Terraform for S3 state + AWS OIDC + GCP WIF (see `docs/ci.md`).

## Gotchas We Hit in Production

- **SageMaker `decider_memory_mb = 128` (C17):** On `ml.g6.xlarge`, `min_memory_required_in_mb` is a placement reservation, not a container memory cap. `8192`, `4096`, and `1024` MB were all refused at placement; `128` MB passes cleanly while the model uses the full 24 GB L4 VRAM.
- **GitHub immutable OIDC subjects:** `infra/bootstrap/main.tf` supports `github_sub_prefix` for accounts with `use_immutable_subject: true` (`repo:owner@id/repo@id:environment:production`).
- **S3 state safety:** `Makefile`'s `init` fails closed if `infra/backend_override.tf` exists and `TF_STATE_BUCKET` is unset, preventing accidental fallback to stale local state.
- **Lambda concurrency limit 10 (C15):** Accounts with a 10-execution limit reject reserved concurrency (`frontdoor_concurrency = -1` disables the reservation).

## Try It Yourself

```bash
# Offline validation (no AWS/GCP credentials required)
make validate
make plan-offline

# Check live stack status / wake / sleep (uses S3 state)
AWS_PROFILE=personal make status
AWS_PROFILE=personal make warm
AWS_PROFILE=personal make sleep
```
