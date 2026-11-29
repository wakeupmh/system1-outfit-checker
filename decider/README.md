# `decider/` — The System 1 Vision Decision Model

**In one sentence:** Serves **Strands Decider E2B v2** (Gemma 4) over HTTP (`/ping` and `/invocations`) to rate outfits and extract visual facts in a **single forward pass — 0 tokens generated**.

## The Core Idea: Why 0 Tokens?

Traditional vision LLMs answer questions by generating text token by token (System 2). That is slow, expensive on a live webcam, and prone to inconsistent formatting.

A **decision model** reads the probability distribution (logits) over a small set of discrete answer tokens in **one forward pass**:

- For `/score` (live meter): asks 5 structured questions about one frame (`outfit` 0–4 level, `person`, `formality`, `palette`, `shoes`).
- For `/choose` (2–3 look picker): asks only **fit for the occasion** + **`person`** for each look, one look at a time.
- For `/facts`: extracts the remaining visual attributes (`formality`, `palette`, `shoes`) once per set of photos so the stylist can explain the pick.

## File Map & Request Flow

```text
POST /invocations  ──►  parse_invocation()  ──►  _run_locked() (bounded GPU lock)
                           │                        │
                           ├─ /score  ──► 5 questions on 1 image  ──► {score, level, facts, ms}
                           ├─ /choose ──► fit + person per look   ──► {pick, confident, margin, looks}
                           └─ /facts  ──► facts per look          ──► {facts, ms}
```

- `app.py` — FastAPI server implementing the SageMaker custom container contract (`8080`, `/ping`, `/invocations`). Loads the model in a background thread so `/ping` answers `503` while weights download (~51 s on AWS) and `200` once ready. Also includes a deterministic `MockDecider` (`DECIDER_MOCK=1`) for fast local tests.
- `questions.py` — All decision prompts, answer classes, and linear calibration constants (`LEVEL_LO`/`LEVEL_HI` and `FIT_LO`/`FIT_HI`) that stretch raw 0–4 levels onto 0–100.
- `Dockerfile` — CUDA 12.8 PyTorch runtime image (`4.52 GB` compressed in ECR).

## Gotchas We Hit in Production

- **Position bias:** Asking the model to pick among 3 photos in one prompt caused it to pick by image order. Scoring each look alone eliminated the bias (`bench/choice_eval.py`).
- **The "cats beating a tank top" bug:** Without checking `person` inside `/choose`, photos with no person in them could outrank plain outfits (`docs/unknowns.md`, M11).
- **GPU contention on stage:** A single GPU processes one request at a time. `_run_locked()` uses a bounded lock timeout and returns `503 {"error": "busy"}` instead of queuing stale requests past SageMaker's 60 s limit.
- **Input hardening:** Invalid occasions, oversized base64 payloads (`> 5 MB`), malformed `data:` URLs, and decompression bombs are rejected with `400` before touching the model.

## Try It Yourself

```bash
# Mock mode (instant, no GPU or download)
DECIDER_MOCK=1 uvicorn decider.app:app --port 8080

# Real model (~10 GB HF download once; auto-selects CUDA -> Apple MPS -> CPU)
DECIDER_MOCK=0 uvicorn decider.app:app --port 8080
```
