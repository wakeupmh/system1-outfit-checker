# Deploy

`make up` builds and deploys the whole system to AWS and Google. `make down` deletes all of it.
Terraform in `infra/` keeps both clouds in one state. By default that is a local file,
`infra/terraform.tfstate`; keep it, since `make down` needs it. With `TF_STATE_BUCKET` set, state lives in
S3 and is shared with the GitHub Actions deploy. `docs/ci.md` covers deploying on merge to `main` and
where each cloud's credentials go.

| Part | Cloud | Resource |
|---|---|---|
| Decider | AWS | SageMaker endpoint on `ml.g6.xlarge`, one inference component that scales between 0 and 1 copies |
| Front door | AWS | Lambda with a public function URL |
| Stylist | Google | Cloud Run service, Gemini key in Secret Manager |
| Web page | Google | Firebase Hosting site |

## Prerequisites

1. **AWS credentials** for an account that can create IAM roles, ECR, SageMaker, Lambda and CloudWatch
   resources. `aws sts get-caller-identity` must work. If they live under a named profile, export
   `AWS_PROFILE=<name>` first: `aws`, `terraform` and the ECR login in the Makefile all read it.
2. **GPU quota.** New accounts often have 0. Check the SageMaker quota `ml.g6.xlarge for endpoint usage`
   in the region you deploy to, and request 1 if it is 0:

   ```bash
   aws service-quotas list-service-quotas --service-code sagemaker --region us-east-1 \
     --query "Quotas[?QuotaName=='ml.g6.xlarge for endpoint usage'].Value"
   ```

3. **A GCP project with a billing account linked.** Cloud Run and Cloud Build need one even inside the
   free tier. Then:

   ```bash
   gcloud auth login
   gcloud auth application-default login
   gcloud auth application-default set-quota-project YOUR_PROJECT
   ```

   `make up` turns on the Google APIs itself, the Cloud Resource Manager API first (`docs/unknowns.md`,
   G13). Without application-default credentials it also runs on the `gcloud auth login` account:
   `GOOGLE_OAUTH_ACCESS_TOKEN=$(gcloud auth print-access-token)` and `GOOGLE_CLOUD_QUOTA_PROJECT` set to
   the project, for that one command, since the token lasts an hour.

4. **A Gemini API key** from [AI Studio](https://aistudio.google.com/apikey). Create it in a project with no
   billing account, to stay on the free tier (`docs/unknowns.md`, G10). It does not have to be `gcp_project`.
5. **Firebase CLI**, logged in: `npm install -g firebase-tools && firebase login`.
6. **Docker**, or Podman behind a `docker` wrapper. The decider image is built for `linux/amd64`, so on Apple
   Silicon the build runs under emulation and is slow. Homebrew 7's core list has no `podman-docker`, so
   write the wrapper yourself: a file named `docker` on the `PATH` with `#!/bin/sh` and `exec podman "$@"`.
   With Podman 5.6 on an M4 it ran an `amd64` container, which reported `x86_64`, and took
   `login --password-stdin`. Or skip all of it: `make decider-image-cloud` builds the decider image on
   CodeBuild, for a laptop without the 18 GB the image takes on disk (`docs/unknowns.md`, C16).
7. **Terraform 1.10 or later**, the AWS CLI, `gcloud` and `curl`. With Homebrew on Apple Silicon:
   `brew install hashicorp/tap/terraform` (the core list has no `terraform` either) and
   `brew install --cask gcloud-cli`.

## Configure

```bash
cp infra/terraform.tfvars.example infra/terraform.tfvars
```

Set `gcp_project` and `gemini_api_key`. Everything else has a default. `infra/terraform.tfvars` is
gitignored.

| Variable | Default | Use |
|---|---|---|
| `aws_region` | `us-east-1` | Where the GPU runs. `ml.g6.xlarge` costs the same in `us-west-2` |
| `gcp_region` | `us-central1` | Cloud Run and Artifact Registry |
| `demo_key` | generated | Value of the `x-demo-key` header for `/score` and `/status`. It ships inside `web/config.js`, so it only keeps out casual callers |
| `admin_key` | generated | Value of the `x-admin-key` header for `/warm` and `/sleep`. Never ships in the page. Read it with `terraform -chdir=infra output -raw admin_key` |
| `enable_gpu` | `true` | `false` skips SageMaker. The front door then calls `decider_url` |
| `instance_type` | `ml.g6.xlarge` | |
| `decider_memory_mb` | `128` | SageMaker placement reservation in MB (not a container memory cap). Keep at `128`; `ml.g6.xlarge` refused `1024`–`8192` MB (`docs/unknowns.md`, C17) |
| `frontdoor_concurrency` | `4` | Caps Lambda cost. Set `-1` if the account's concurrency limit is 10, which rejects any reservation |
| `hosting_site_id` | `outfit-<random>` | Pin it to keep one URL across `down` and `up` |
| `repo_url` | `https://github.com/wakeupmh/system1-outfit-checker.git` | Git repo URL CodeBuild clones for `make decider-image-cloud` |

To build the decider on another base image, run `make up DECIDER_BASE=<image>`.

## Commands

| Command | Does |
|---|---|
| `make up` | Creates the image repos, pushes the decider to ECR, builds the stylist with Cloud Build, applies everything, writes `web/config.js` and deploys the page. Safe to rerun: unchanged images are not rebuilt |
| `make decider-image-cloud` | Builds the decider image for the commit the tree is on, on CodeBuild, and pushes it to ECR under the tag `make up` looks for. Six and a half minutes. `decider/` has to be committed and pushed |
| `make warm` | Sets the decider to one copy with the admin key. Returns 202 `{"state": "warming"}` |
| `make status` | Prints `cold`, `warming` or `live` |
| `make sleep` | Sets the decider to zero copies. The GPU instance goes away |
| `make down` | Deletes every resource on both clouds, image repos included |
| `make plan` | Shows what `make up` would change |
| `make plan-offline` | Plans the whole stack with no credentials, for checking the Terraform |
| `make fmt`, `make validate` | Format and validate the Terraform |

`make up` prints the page URL at the end. `terraform -chdir=infra output` shows the rest.

## Cold start

The decider scales to zero. At zero, SageMaker rejects every request and the front door answers
`503 {"state": "cold"}`. Only `POST /warm` with the admin key starts it: `make warm`, or the page's
"Warm up" button, which asks for the presenter key once per tab. Visitors only have the demo key, so they
cannot start the GPU, and a cold `/score` does not wake it.

SageMaker has to start a GPU instance, pull the image and download about 10 GB of weights from
Hugging Face. AWS says this takes several minutes. Its health check allows 15 minutes.

A target tracking policy removes the copy after a stretch with no traffic. Application Auto Scaling's
scale-in alarm usually wants about 15 minutes of low invocations, and the scale-in cooldown is 30 minutes,
so a warmed copy should survive roughly 30 to 45 minutes of no traffic. Idle GPU time costs about $0.56
per extra half hour in us-east-1. This is not measured yet; see the checklist.

**Before a talk:** run `make warm` 20 minutes ahead and `make status` until it says `live`. Then open the
page so frames keep the copy busy, or run `make warm` again close to the start. Run `make sleep` after.

`make warm` also calls the stylist's `/health`, so Cloud Run starts it before the talk. The page calls it again
each time DECIDIR is pressed, so a stylist that scaled to zero since then starts while the decider works, and its
cold start does not eat into the 25 s the page waits for "Por quê?". The path is `/health` and not `/healthz`:
on Cloud Run, Google's front end answers `/healthz` itself and the container never sees it (`docs/unknowns.md`,
G15).

The stylist scales to zero too. Cloud Run stopped it after about 10 idle minutes, and the first `/style` after
that took 10.6 s end to end, 7 s of them before the container answered at all; warm, a reply takes 1.1 s
(`docs/unknowns.md`, G16). That fits inside the 25 s the page waits, but the wake-up call at DECIDIR is what
keeps "Por quê?" short.

The page stops sending frames on Stop, when its tab is hidden, and after 5 minutes live, so a forgotten tab
does not keep the copy busy. Scale-in then takes it back to zero.

`make up` itself creates the endpoint with one live instance, so the GPU bills from the end of `make up`
until the copy scales in or you run `make sleep`.

## Costs

| Item | Cost |
|---|---|
| `ml.g6.xlarge` while a copy runs | $1.1267 per hour in `us-east-1` and `us-west-2` (AWS price list, see `docs/unknowns.md` C5) |
| GPU at zero copies | nothing |
| Lambda, Cloud Run, Firebase Hosting | nothing at idle, free tiers at demo traffic |
| CodeBuild, when `make decider-image-cloud` runs | about $0.07 a build: six and a half minutes at $0.01 a minute at `BUILD_GENERAL1_MEDIUM`, a list price not checked in this session. Nothing at idle |
| Gemini | free tier with a key from a project that has no billing account: 15 requests a minute per model, and inputs may be used by Google, so the stylist only sees text. A key from the project the billing account is linked to is on prepaid credits (`docs/unknowns.md`, G7, G10) |

What still bills at idle, at list prices not checked in this session:

- ECR storage, about $0.10 per GB-month. The decider image is 4.52 GB compressed, and the repo keeps the
  last 3 tags.
- Artifact Registry storage past the free 0.5 GB, about $0.10 per GB-month.
- Secret Manager, $0.06 per secret version per month past the free 6.
- CloudWatch log storage, kept 7 days. Application Auto Scaling's own scale-in alarms are free.

`make down` removes all of these.

## First-run checklist

### Before any AWS spend: does it score your outfits?

Every model result so far comes from curated photos. Check webcam frames of you first, on CPU:

1. Take a few webcam photos of yourself in each of three outfits and name them `lounge_1.jpg`,
   `plain_1.jpg`, `styled_1.jpg` and so on, in one folder.
2. `python bench/outfit_eval.py decider --dir <folder>` (downloads about 10 GB once).
3. Go ahead if it prints PASS with clear gaps between the group means. If not, try
   `python bench/outfit_eval.py siglip --dir <folder>` before deploying anything.

### On the account

These items from `docs/unknowns.md` need a real account. Record the results there.

- [x] **C4 quota.** Verified on 2026-11-28: quota is 1 in `us-east-1` (`ml.g6.xlarge`).
- [x] **M3 GPU fit.** Verified on 2026-11-29: `outfit-decider` reached `InService` in 6 min 8 s with `decider_memory_mb = 128` (C17 — placement reservation, not a container memory cap; 8192/4096/1024 MB were refused by SageMaker). Container loaded weights onto CUDA in 57 s and `make status` answered `live`.
- [x] **M4 latency.** Verified on 2026-11-29: `/score` 257–267 ms server-side (819 ms first call), 1.5–1.6 s round-trip; 3-look `/choose` 0.5 s model time, 1.9–2.4 s in Chromium against the hosted page (`REHEARSAL OK`).
- [x] **C3 scale from zero.** Verified on 2026-11-29: `make sleep` reached `cold` in 20 s; cold `/score` returned `503 {"state": "cold"}` and left `make status` at `cold`; `make warm` from 0 copies reached `live` in 194 s (3 min 14 s; budget 6–8 min from 0 instances).
- [ ] **Scale in.** How long an idle copy lives before `make status` says `cold`.
- [x] **C8 function URL.** Verified on 2026-11-28 from the hosted page in Chromium: `GET /status` 200 and
      `POST /choose` 503 `cold`, with the GPU off. Lambda adds both public statements itself (C8).

## When every Google request hangs

On a network whose IPv6 route reaches nothing, `gcloud` and `pip` try the IPv6 addresses first and wait out
the whole timeout on each, while browsers and `curl` fall back to IPv4 by themselves. The `gcloud-cli` cask
then sits at its installer script, and `gcloud info --run-diagnostics` at "Checking network connection". The
fix is to keep IPv6 on the Mac link-local, which needs no admin password:

```bash
networksetup -setv6LinkLocal Wi-Fi          # undo with networksetup -setv6automatic Wi-Fi
```

The setting belongs to the Wi-Fi service, not to one network, so it should hold at the venue too. What was
seen is in `docs/unknowns.md`, G9.

## When Firebase does not work from Terraform

Terraform adds Firebase to the project with `google_firebase_project` and creates the hosting site. If
that step fails, usually because the account has not accepted the Firebase terms, add Firebase once by
hand and rerun `make up`:

```bash
firebase projects:addfirebase YOUR_PROJECT
```

If the project already had Firebase, import it first:
`terraform -chdir=infra import google_firebase_project.this projects/YOUR_PROJECT`.
