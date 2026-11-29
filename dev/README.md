# `dev/` — Local Stack, E2E Tests & Stage Rehearsal

**In one sentence:** Scripts to run the full 3-service stack on one laptop (`localhost:9000`), verify the browser UX in CI, test the real Lambda zip locally, and rehearse the live talk flow.

## The Core Idea: Rehearse Like Production, Test Without Cloud Spend

Every layer can be exercised locally before touching AWS or GCP:

- **Mock mode (`dev/run.sh`)** starts deterministic `MockDecider` (`:8080`), `CannedLlm` stylist (`:8081`), and `frontdoor.local` (`:9000`) in ~2 seconds — fast enough for Playwright CI on every PR.
- **Real-model mode (`DECIDER_MOCK=0 dev/run.sh`)** runs the actual Strands Decider E2B v2 on your laptop's GPU (Apple MPS on Mac or CUDA on Linux) — this is also **Plan B** if venue Wi-Fi drops on stage.

## File Map

- `run.sh` — Starts `decider`, `stylist`, and `frontdoor.local` together with an `EXIT` trap that cleans up child processes.
- `docker-compose.yml` — Same 3-service local stack in Docker containers.
- `e2e.js` — Headless Chromium Playwright test (run in CI on every PR): verifies Termômetro live scoring, `503 cold` + masked presenter-key dialog (`#key-dialog`), tab pause/resume, 3-look upload + `/choose` + stylist + fallback retry, and 0 unexpected console errors.
- `rehearse.js` — Real-model stage rehearsal script: drives **Escolher o look** in Chromium against `localhost:9000` (Plan B) or `BASE=https://<hosting-url>` (Plan A) and verifies the known picks (*blazer* for "Jantar romântico", *plain tank* for "Corrida no parque").
- `lambda_check.py` — Runs the exact Terraform-packaged `frontdoor.zip` inside `public.ecr.aws/lambda/python:3.13` to catch missing runtime imports before deploying.
- `fixtures.py` — Generates tiny stand-in JPEGs when `bench/.images` is absent (such as in CI).

## Try It Yourself

```bash
# 1. Start the local stack (mock mode)
dev/run.sh

# 2. Run the Playwright e2e suite in another terminal
NODE_PATH=$(npm root -g) node dev/e2e.js

# 3. Rehearse against the deployed page (warm GPU first with `make warm`)
BASE=https://outfit-ec4ca11d.web.app NODE_PATH=$(npm root -g) node dev/rehearse.js
```
