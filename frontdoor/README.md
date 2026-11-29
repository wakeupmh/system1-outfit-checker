# `frontdoor/` — The Serverless Gatekeeper

**In one sentence:** An AWS Lambda Function URL proxy that authenticates browser requests, forwards vision calls to SageMaker, and lets the presenter wake or sleep the GPU.

## The Core Idea: Why Put Lambda in Front of SageMaker?

Browsers cannot safely hold AWS credentials, and SageMaker endpoints do not speak CORS or distinguish public visitors from the presenter. `frontdoor/` solves three problems in ~200 lines of Python:

1. **Two-key split:**
   - `x-demo-key` (public, shipped in `web/config.js`) allows `/score`, `/choose`, `/facts`, and `/status`.
   - `x-admin-key` (secret, never in the browser bundle) is required for `/warm` and `/sleep`, so visitors cannot run up the GPU bill.
2. **Cold requests stay cold:** Calling `/score` or `/choose` while the GPU is at 0 copies returns `503 {"state": "cold"}` immediately without waking the endpoint.
3. **One handler, two backends:** `SageMakerBackend` runs in AWS Lambda; `HttpBackend` talks to a local `decider` on `localhost:8080` so local dev exercises the exact same routing and auth code.

## File Map & Request Flow

```text
Browser ──► Lambda Function URL (handler.py)
               ├─ GET  /status           ──► DescribeInferenceComponent  ──► cold | warming | live
               ├─ POST /warm  (admin)    ──► UpdateRuntimeConfig(copy=1) ──► 202 warming | live
               ├─ POST /sleep (admin)    ──► UpdateRuntimeConfig(copy=0) ──► 202 cold
               └─ POST /score|/choose|/facts ──► InvokeEndpoint          ──► 200 JSON | 503 cold/warming
```

- `handler.py` — Pure-stdlib + `boto3` Lambda handler (`Backend` protocol, `SageMakerBackend`, `HttpBackend`, auth checks, and status mapping).
- `local.py` — Tiny local HTTP server on port `9000` that serves `web/`, injects a local `config.js` (`demoKey: "dev"`), and routes API calls through `handler.py`.

## Gotchas We Hit in Production

- **Warmup `503` vs `502`:** While the decider container is loading weights, SageMaker wraps its `503` in a `ModelError`. `SageMakerBackend` checks `OriginalStatusCode == 503` and maps it cleanly to `503 {"state": "warming"}` instead of `502`.
- **Timeout vs cold in local mode:** `HttpBackend` distinguishes `TimeoutError` (`504`) from connection refused (`503 cold`) and guards `json.loads` (`502`) so slow local CPU inference isn't misreported as "model asleep".
- **Lambda Function URL permissions:** Public Function URLs automatically receive `FunctionURLAllowPublicAccess`, so Terraform only adds `InvokeFunction` (`docs/unknowns.md`, C8).

## Try It Yourself

```bash
# Run local frontdoor + web UI on http://localhost:9000 (expects decider on :8080)
python -m frontdoor.local

# Test the actual Lambda zip inside the official AWS Lambda Python 3.13 container
python dev/lambda_check.py
```
