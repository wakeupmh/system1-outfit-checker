# AGENTS.md

Guide for coding agents and contributors working in `system1-outfit-checker` (*O look do mozão*).

## Mental Model

This project pairs **two different kinds of AI models** across two clouds:

1. **System 1 — Decision Model (`decider/`, AWS SageMaker `ml.g6.xlarge` L4):**
   Runs Strands Decider E2B v2 (Gemma 4) in a **single forward pass per look (0 tokens generated)** to score outfit fit and extract discrete visual facts (`person`, `formality`, `palette`, `shoes`). Fast (~257 ms `/score`, ~0.5 s `/choose`), deterministic, and scale-to-zero.
2. **System 2 — Stylist LLM (`stylist/`, Google Cloud Run + Gemini Flash-Lite):**
   Receives **structured text facts only — never images** — and writes 2–4 short sentences in Brazilian Portuguese explaining the pick (or suggesting what to wear when none fits).
3. **Front Door (`frontdoor/`, AWS Lambda Function URL):**
   Thin auth/routing proxy between the browser and SageMaker (`x-demo-key` for visitors, `x-admin-key` for `/warm` and `/sleep`).
4. **Web App (`web/`, Firebase Hosting):**
   Zero-build vanilla HTML/CSS/JS SPA with two modes: **Escolher o look** (`#look`) and **Termômetro** (`#termometro`).

`docs/contract.md` is the canonical API and UX specification. `docs/unknowns.md` is the engineering log of every measured benchmark and production gotcha.

## Repository Map

- `decider/` — FastAPI + Strands Decider E2B v2 container (`/ping`, `/invocations`)
- `frontdoor/` — AWS Lambda handler + local dev HTTP server (`local.py`)
- `stylist/` — Google ADK + Gemini Flash-Lite agent (`/style`, `/health`)
- `web/` — Neobrutalist SPA (`index.html`, `app.js`, `style.css`)
- `infra/` — Multi-cloud Terraform (AWS + GCP) and `infra/bootstrap/` (keyless OIDC/WIF + S3 state)
- `dev/` — Local runner (`run.sh`), Playwright e2e (`e2e.js`), stage rehearsal (`rehearse.js`), Lambda zip check (`lambda_check.py`)
- `bench/` — Offline evaluation scripts (`outfit_eval.py`, `choice_eval.py`)
- `tests/` — Pytest suite (139 tests, runs in ~4 s without GPUs or API keys)

## Hard Rules & Production Footguns

- **Never commit secrets or real photos:** `infra/terraform.tfvars`, `infra/terraform.tfstate`, `web/config.js`, `admin_key`, `GEMINI_API_KEY`, and presenter photos must stay out of git and logs.
- **Stop GPU billing after cloud tests:** `ml.g6.xlarge` bills ~$1.13/h while warm. Always run `make sleep` and confirm `make status` returns `{"state": "cold"}`. Never run `make down` without explicit user approval.
- **Never raise `decider_memory_mb` above `128`:** On `ml.g6.xlarge`, `min_memory_required_in_mb` is a SageMaker placement reservation, not a container memory cap. Values of 1024/4096/8192 MB are rejected at placement (`docs/unknowns.md`, C17).
- **Never compare multiple looks in one prompt:** Decision models exhibit strong position bias across multi-image prompts (`bench/choice_eval.py`). Always score each look independently as `/choose` does.
- **Keep `person` in `/choose`:** Without gating on person visibility, non-outfit photos (e.g., cats) can outrank plain clothes (`docs/unknowns.md`, M11).
- **Respect S3 Terraform state:** `Makefile` fails closed if `infra/backend_override.tf` exists and `TF_STATE_BUCKET` is unset (unless `TF_LOCAL_STATE=1` is passed). Never mix local state and S3 state for the same deployment.
- **Keep `NONE_FIT_MAX = 25` in sync** between `web/app.js` and `stylist/app.py` (when all looks score `< 25/100`, the UI shows `NENHUM COMBINA` and the stylist suggests alternatives).

## Verification Before Pushing

Work on a feature branch and open a PR against `main`. Merging to `main` automatically deploys to AWS + GCP via `.github/workflows/deploy.yml` (unless only `docs/**`, `**.md`, `bench/**`, or `tests/**` changed).

```bash
# 1. Python unit tests (139 tests)
.venv/bin/python -m pytest -q

# 2. Local browser e2e test (start mock stack first)
DECIDER_MOCK=1 STYLIST_MOCK=1 dev/run.sh   # terminal 1
NODE_PATH=$(npm root -g) node dev/e2e.js   # terminal 2

# 3. Terraform checks (when touching infra/)
terraform -chdir=infra fmt -check -recursive
terraform -chdir=infra validate
```
