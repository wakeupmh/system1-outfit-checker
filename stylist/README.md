# `stylist/` — The System 2 Text-Only Agent

**In one sentence:** A Google ADK + Gemini Flash-Lite service on Cloud Run that turns the decider's numeric verdict into friendly, 2–4 sentence fashion advice in Brazilian Portuguese — **without ever seeing the photo**.

## The Core Idea: Explainable & Private by Design

Because the System 1 decider already extracted the structured facts (`fit`, `margin`, `formality`, `palette`, `person`, `shoes`), the stylist never needs the image:

- **Privacy:** No faces or photos ever reach Gemini's API (important on the free tier, `docs/unknowns.md` G1).
- **Speed & cost:** ~500 text tokens in, ~100 out — answers in **~1 s** warm on `gemini-3.5-flash-lite`.
- **Stage resilience:** If the primary model hangs or rate-limits, the stylist hands over to `gemini-3.1-flash-lite` using the remaining time budget, and at `20 s` falls back to a deterministic pt-BR summary of the numbers (`fallback: true`) so the demo never stalls.

## File Map & Request Flow

```text
POST /style (Verdict or Choice JSON, text only)
   └─► describe() / describe_choice() (Portuguese labels + Look A/B/C + NONE_FIT_MAX < 25)
         └─► gemini-3.5-flash-lite  ──(timeout/error)──►  gemini-3.1-flash-lite  ──(20 s)──►  fallback_advice()
```

- `app.py` — FastAPI app, Pydantic request validation (`Choice`, `Verdict`, `StyleRequest`), Portuguese prompt builders (`INSTRUCTION`, `CHOICE_INSTRUCTION`), `Stylist` runner with remaining-deadline budgeting, and `CannedLlm` (`STYLIST_MOCK=1`).
- `Dockerfile` & `requirements.txt` — Lightweight Python container deployed to Cloud Run (`1 vCPU`, `512 MiB`, scale `0 ↔ 1`).

## Gotchas We Hit in Production

- **Google's `/healthz` trap on Cloud Run:** Cloud Run intercepts `/healthz` at Google's frontend and returns 404 before reaching the container (`docs/unknowns.md`, G15). The stylist serves `/health` (and keeps `/healthz` for local dev).
- **No raw enum keys in prompts:** Passing `smart_casual` caused Gemini to quote `"smart_casual"` verbatim on screen, so `FORMALITY_PT` and `PALETTE_PT` translate labels to Portuguese before prompting.
- **Matching the UI:** `describe_choice()` uses `Look A / B / C` (G18), handles the `NENHUM COMBINA` case when every look scores `< 25/100`, and cleans up `InMemoryRunner` sessions in a `finally:` block to avoid unbounded memory growth.
- **API key vs Vertex mode:** `google-adk` defaults to `GOOGLE_GENAI_USE_ENTERPRISE=1` on Cloud Run unless overridden to `0` (`docs/unknowns.md`, G5).

## Try It Yourself

```bash
# Mock mode (no API key required)
STYLIST_MOCK=1 uvicorn stylist.app:app --port 8081

# Real Gemini mode
STYLIST_MOCK=0 GOOGLE_API_KEY=your_key uvicorn stylist.app:app --port 8081
```
