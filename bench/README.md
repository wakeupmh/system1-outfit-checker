# `bench/` — Measuring Before Deploying

**In one sentence:** Offline evaluation scripts that benchmark decision models and prompt designs on curated and real webcam photos — before spending a cent on cloud GPUs.

## The Core Idea: Prove the Model Works on Real Photos First

Curated fashion datasets look nothing like conference-stage lighting or bedroom mirrors. `bench/` answers two concrete questions locally (on CPU, Apple MPS, or CUDA):

1. **Does the model separate real outfits reliably?** (`outfit_eval.py`)
2. **Does it pick the right look for an occasion — regardless of photo order?** (`choice_eval.py`)

## File Map

- `outfit_eval.py` — Scores a labelled folder of photos (`lounge_*.jpg`, `plain_*.jpg`, `styled_*.jpg`) using the app's exact `questions.py` prompt (or compares against SigLIP2) and reports per-group means and ROC-AUC. Supports `--device auto|mps|cuda|cpu`.
- `choice_eval.py` — Downloads the studio benchmark trio (`bench/.images/`, gitignored) or reads `--dir <folder>`, runs `/choose` across occasions, and tests all permutations to prove order never decides the winner.

## Gotchas We Caught Here

- **Position bias:** Comparing 3 images inside a single `choice` prompt made the model pick by slot position. Scoring each look independently fixed it completely.
- **Real photos score ~1 level lower than stock photos:** Measuring this early showed why `decider/questions.py` stretches the raw 0–4 scale (`LEVEL_LO`/`LEVEL_HI`, `FIT_LO`/`FIT_HI`).
- **SigLIP2 alone wasn't enough:** It ranked stock styled photos well, but failed to separate "no person" from plain clothes and inverted a real phone-photo pair (`docs/unknowns.md`, M6).

## Try It Yourself

```bash
# Run occasion-choice benchmark on the studio trio (auto-detects MPS/CUDA/CPU)
python bench/choice_eval.py --threads 4

# Test your own looks (keep photos outside the repo!)
python bench/outfit_eval.py decider --dir /path/to/named/looks --device auto
python bench/choice_eval.py --dir /path/to/looks --occasion "jantar romântico" --occasion "corrida no parque"
```
