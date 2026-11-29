# `tests/` — Fast Unit Tests for an AI Stack (No GPU or API Keys)

**In one sentence:** 139 pytest unit tests covering `decider/`, `frontdoor/`, `stylist/`, and `questions.py` that run in **~4 seconds** with zero cloud calls, GPUs, or Gemini keys.

## The Core Idea: Test the Contract & Failure Modes, Not Model Weights

AI demos fail on stage because of **glue code and edge cases** — a `503` mapped to `502`, a hanging Gemini call, a malformed base64 image, or a prompt quoting raw English enum keys. Each test file isolates those behaviors with lightweight fakes:

- **`MockDecider` & `fake_decider`** — Deterministic local HTTP server testing `HttpBackend` timeouts, cold/warming states, and auth headers.
- **`CannedLlm`, `RecordingLlm`, `SlowLlm`, `RefusingLlm`, `SilentLlm`** — Custom `BaseLlm` test doubles that prove the stylist never sees images, sends Portuguese labels (`Look A/B/C`), handles `NENHUM COMBINA`, hands over to the fallback model using remaining deadline budget, and returns deterministic numbers at timeout.

## File Map

- `test_questions.py` — Pins prompt wording, discrete answer options, `person` gating, and linear 0–100 calibration math.
- `test_decider.py` — Tests `/ping` (503 while loading, 200 ready), `/score`, `/choose`, `/facts`, bounded GPU lock (`503 busy`), payload caps, decompression-bomb protection, and malformed `data:` URLs.
- `test_frontdoor.py` — Tests `x-demo-key` / `x-admin-key` auth, CORS, `SageMakerBackend` (`503 → warming`, `cold`, `live`, `warm`/`sleep`), and `HttpBackend` (`TimeoutError → 504`, connection errors → `503 cold`, bad JSON → `502`).
- `test_stylist.py` — Tests text-only privacy guarantee, pt-BR prompts & `Look A/B/C` naming, `NENHUM COMBINA`, model failover, session cleanup, input bounds/sanitization, and optional `DEMO_KEY` auth.

## Try It Yourself

```bash
# Run the full suite (139 tests, ~4 s)
.venv/bin/python -m pytest -q

# Run a single module
.venv/bin/python -m pytest tests/test_stylist.py -v
```
