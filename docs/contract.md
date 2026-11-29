# Contract

Every component builds against this file. Change it here first.

## Parts

| Dir | Runs on | Job |
|---|---|---|
| `decider/` | SageMaker inference component (GPU), or Docker locally (CPU) | Answers the outfit questions for one frame |
| `frontdoor/` | AWS Lambda with a function URL | Auth, routing to the decider, warm-up and status |
| `stylist/` | Google Cloud Run | ADK agent with Gemini that turns a verdict into advice. Gets text only |
| `web/` | Firebase Hosting | Webcam page |
| `infra/` | Terraform, AWS and Google providers in one state | All cloud resources. Turns on the Cloud Resource Manager API before the other Google services, because the provider reads them through it (`docs/unknowns.md`, G13) |
| `dev/` | Docker Compose | The whole system on one machine |

## Questions (one source of truth)

`decider/questions.py` holds the question set and the display calibration. Nothing else defines questions.

- `outfit`: `score` question, 5 levels, lowest first (`LEVELS` in `decider/questions.py`).
- `person`: `noul`, "Is a person with their clothes visible?"
- `formality`: `choice` over `athleisure`, `casual`, `smart_casual`, `formal`, `party`.
- `palette`: `choice` over `neutral`, `monochrome`, `earthy`, `pastel`, `bold`.
- `shoes`: `noul`, "Are shoes visible?"

All five go in one request, so the model reads the image once.

Calibration: measured levels sit between about 0.5 and 3.2 (`docs/unknowns.md`).
`score = clamp(round(100 * (level - LEVEL_LO) / (LEVEL_HI - LEVEL_LO)), 0, 100)` with
`LEVEL_LO = 0.5`, `LEVEL_HI = 3.2`. When `person < 0.5`, `score = 0`.

## Verdict

Every hop returns the same JSON for a scored frame:

```json
{
  "score": 72,
  "level": 2.44,
  "probs": [0.01, 0.08, 0.40, 0.38, 0.13],
  "facts": {"person": 0.97, "formality": "smart_casual", "palette": "neutral", "shoes": 0.91},
  "ms": 143.2,
  "model": "StrandsAgents/strands-decider-E2B-gemma4-v2-2611"
}
```

## Decider container (`decider/`)

SageMaker custom container rules: listens on port 8080, started as `docker run <image> serve`.

- `GET /ping` returns 200 once the model is loaded, 503 before.
- `POST /invocations` with body `{"image": "<base64 JPEG, optional data: prefix>"}` returns a Verdict.
  400 for a body that is not an image.

Env:

| Var | Default | Meaning |
|---|---|---|
| `DECIDER_MODEL` | `StrandsAgents/strands-decider-E2B-gemma4-v2-2611` | Hugging Face id |
| `DECIDER_DEVICE` | `cuda` if available, else `mps` if available, else `cpu` | |
| `DECIDER_MOCK` | unset | `1` returns a deterministic fake Verdict without loading a model |

The container downloads the weights from Hugging Face at startup.

The image is built from `decider/` on the laptop by `make up`, or on CodeBuild when the laptop lacks the disk
for it: `make decider-image-cloud` builds the commit the tree is on, under the tag `make up` computes from the
same files, so `make up` then finds the image in ECR and skips its own build.

## Front door (`frontdoor/`)

Lambda function URL (payload format 2.0). `/score` and `/status` need header `x-demo-key: <DEMO_KEY>`,
which ships in the page. `/warm` and `/sleep` need `x-admin-key: <ADMIN_KEY>`, which never ships in the
page. A missing or wrong key is 401, and an empty key locks its routes. CORS is set on the function URL,
not in code. The URL is public, so Lambda adds the public `InvokeFunctionUrl` statement itself; Terraform
adds only `InvokeFunction`, which new URLs need as well (`docs/unknowns.md`, C8).

| Route | Does | Returns |
|---|---|---|
| `POST /score` | Body `{"image": ...}` passed to the decider | 200 Verdict. 503 `{"state": "cold"}` or `{"state": "warming"}` when the inference component has no copy |
| `POST /warm` | Sets the inference component's desired copy count to 1 | 202 `{"state": "warming"}` |
| `POST /sleep` | Sets the desired copy count to 0 | 202 `{"state": "cold"}` |
| `GET /status` | Reads the inference component | 200 `{"state": "cold" \| "warming" \| "live"}` |

`state` is derived from the inference component: current copies > 0 means `live`, desired > current means
`warming`, else `cold`.

Env: `DEMO_KEY`, `ADMIN_KEY`, `BACKEND` (`sagemaker` or `http`), `ENDPOINT_NAME`, `INFERENCE_COMPONENT` (sagemaker),
`DECIDER_URL` (http, for local runs). With `BACKEND=http`, `/warm` and `/sleep` are no-ops and `/status`
is `live` when `DECIDER_URL/ping` answers 200.

## Stylist (`stylist/`)

Cloud Run service, port from `$PORT` (default 8080). Its image is built on Cloud Build as Terraform's own
service account, `<name>-cloudbuild`, because a new project's default one has no role (`docs/unknowns.md`,
G14).

- `POST /style` with body `{"verdict": <Verdict>}` returns `{"advice": "<2 to 4 short sentences in pt-BR>"}`.
- The agent sees the verdict's score, level, and facts only. Never an image.
- Both Verdict and Choice prompts and fallback replies are in Brazilian Portuguese (`docs/unknowns.md`, G17).
  The dress code and palette go in in Portuguese (`esporte fino`, `neutra`), the way the page shows them.
  Given the identifiers, the model quoted `smart_casual` back on screen.
- `GET /health` returns 200, and so does `GET /healthz`. The page and `make warm` call `/health`, because on
  Cloud Run Google's front end answers `/healthz` itself and the container never sees it (`docs/unknowns.md`,
  G15).
- The stylist answers within `STYLIST_TIMEOUT_S` (default 20), split evenly across its models. When a model is
  late, refuses, fails or says nothing, the stylist asks the next one, `STYLIST_FALLBACK_MODELS` (default
  `gemini-3.1-flash-lite`). When the last of them does too, `/style` still answers 200 with
  `{"advice": "<a plain reading of the numbers>", "fallback": true}`. The show goes on and the numbers are
  true either way; the page shows a fallback in muted italics. Each hand-over goes to the log.

Env: `GOOGLE_API_KEY`, `GOOGLE_GENAI_USE_ENTERPRISE=0`, `STYLIST_MODEL` (default `gemini-3.5-flash-lite`),
`STYLIST_FALLBACK_MODELS` (comma list, default `gemini-3.1-flash-lite`; empty for none),
`STYLIST_TIMEOUT_S` (default 20), `ALLOWED_ORIGINS` (comma list), `STYLIST_MOCK=1` for a canned answer.

Why those models (`docs/unknowns.md`, G7, G8): on a free-tier key the full flash models answered "high demand"
or did not answer at all on every try, and `gemini-3.5-flash-lite` answered in about 0.9 s.
`gemini-flash-lite-latest` is that same model under another name, and `gemini-3.1-flash-lite` is the only other
lite model that answered there, so it is the fallback. The free tier allows 15 requests a minute per model, so
the fallback has its own 15. The Google client retries a refusal for minutes, which is why each model gets a
time limit.

## Web (`web/`)

Static files. `web/config.js` sets `window.OUTFIT_CONFIG = {frontdoorUrl, stylistUrl, demoKey}`.
`make up` writes it from Terraform outputs and it is gitignored. Locally, `frontdoor/local.py` serves `/config.js` from its own env.

The page is a state machine: `off -> starting -> cold -> warming -> live`, plus `paused` and `error`.
It enters `paused` when the tab is hidden or after 5 minutes of `live`, and `off` (camera released) on Stop.
In `live` it sends one frame at a time to `POST /score`. In `cold` it shows a "Warm up" button
that asks for the presenter key once per tab, calls `POST /warm`, then polls `GET /status` every 5 s. "Style me" posts the last Verdict to the
stylist and shows the advice.

## Ports for local runs

decider 8080, front door 9000 (also serves `web/`), stylist 8081.

## Choose a look (the talk's main demo)

The page's "Escolher o look" mode picks one of 2 or 3 looks for an occasion. Measured on CPU
(`bench/choice_eval.py`): asking one `choice` question over several images is position-biased, so each look
is scored **alone** against the occasion and the highest wins. The same two looks swap places between
"dinner date" and "morning run".

### Questions

`decider/questions.py` adds `occasion_fit(occasion)`, a `score` question with these levels, lowest first:

1. "Wrong for it: would look out of place or be impractical."
2. "Poor fit: wearable but clearly not what the occasion asks for."
3. "Acceptable: fits the occasion without standing out."
4. "Good fit: suits the occasion well."
5. "Ideal: exactly what this occasion calls for."

Instructions: "How well does the visible outfit suit {occasion}? Judge only the clothes, shoes and
accessories, not the person." State: "The plan: {occasion}."

Each look's `/choose` request carries `fit` and `person`, nothing else. Time goes by pass through the model:
one question is one pass and several questions are two, whichever they are. On the presenter's Mac a look
costs 1.7 s asked for its fit alone and 2.1 s for the fit and `person`, against 3.3 s for all five questions
(`docs/unknowns.md`, M9). The three other facts, `formality`, `palette` and `shoes`, come from `/facts`
when they are needed.

Calibration: measured fit levels sit between about 0.9 and 2.3.
`fit = clamp(round(100 * (level - FIT_LO) / (FIT_HI - FIT_LO)), 0, 100)` with `FIT_LO = 0.8`,
`FIT_HI = 2.4`. When `person < 0.5`, `fit = 0`. The pick is the highest `level`. `margin` is the winner's
level minus the runner-up's; `confident` is `margin >= 0.4` (measured margins: 0.32 to 1.41). A look with no
person in view ranks as level 0, like its fit. `person` stays in `/choose` for that: asked for its fit
alone, a photo with nobody in it reaches level 2.2 (`docs/unknowns.md`, M11).

### Choice

```json
{
  "occasion": "jantar romântico",
  "pick": 1,
  "confident": true,
  "margin": 0.88,
  "looks": [
    {"fit": 18, "level": 1.09, "probs": [0.3, 0.4, 0.2, 0.08, 0.02]},
    {"fit": 73, "level": 1.97, "probs": [0.05, 0.2, 0.4, 0.3, 0.05]}
  ],
  "ms": 2512.4,
  "model": "StrandsAgents/strands-decider-E2B-gemma4-v2-2611"
}
```

`pick` is a 0-based index into `looks`, which keeps the request's order.

### Facts

The four fact questions of a Verdict, answered for each photo in one request, with the state "A webcam photo.":

```json
{
  "facts": [
    {"person": 0.95, "formality": "athleisure", "palette": "neutral", "shoes": 0.13},
    {"person": 0.79, "formality": "casual", "palette": "pastel", "shoes": 0.12}
  ],
  "ms": 8430.1,
  "model": "StrandsAgents/strands-decider-E2B-gemma4-v2-2611"
}
```

`facts[i]` belongs to `images[i]`.

### Routes

- Decider: `POST /invocations` with `{"occasion": "<1 to 120 chars>", "images": [2 or 3 base64 JPEGs]}`
  returns a Choice, and with `{"images": [1 to 3 base64 JPEGs]}` returns Facts. A body with `image` still
  returns a Verdict. 400 for anything else. The looks go through the engine one at a time.
- Front door: `POST /choose` and `POST /facts`, demo key, same bodies, and 503 cold or warming as for
  `/score`.
- Stylist: `POST /style` also accepts `{"choice": <Choice>}` and returns `{"advice": ...}`: 2 to 4 short
  sentences in Brazilian Portuguese saying why the pick suits the occasion, referring to looks by letter
  (`Look A`, `Look B`, `Look C`; `docs/unknowns.md`, G18). When every look's `fit < 25` (`NONE_FIT_MAX`),
  it notes that none suits the occasion and suggests what to wear instead. Each look's `facts` are optional:
  with them the agent explains from the fits and the facts, without them from the fits and the margin alone,
  and never from an image. `{"verdict": ...}` keeps working. A late or refused call returns the fallback
  reply described under Stylist.
- `DECIDER_MOCK=1` returns a deterministic Choice and Facts built from a hash of each image, and of the
  occasion for the fit.

### Page

Two modes on one page: **Termômetro** (the live meter, unchanged state machine) and **Escolher o look**.
In Escolher o look, each of 2 or 3 slots takes a webcam snapshot or a file upload, the occasion comes
from preset chips or free text, and "Decidir" calls `wakeStylist()` (`GET /health` on the stylist so Cloud Run
warms while the decider works) and posts to `/choose`. The result reveals each look's fit bar, marks the pick
(`VITÓRIA DO A/B/C`), and shows the margin. When every look has `fit < 25` (`NONE_FIT_MAX`), the page shows
`NENHUM COMBINA` and offers "Pedir sugestão ao estilista". Otherwise, when `confident` is false it shows
`EMPATE TÉCNICO` and offers "Pedir desempate ao estilista". Ten seconds after reveal (`FACTS_PREFETCH_MS`),
if the same decision is still on screen, the page prefetches `/facts` in the background. Clicking "Por quê?",
"Pedir desempate ao estilista", or "Pedir sugestão ao estilista" waits for `/facts` if not already prefetched,
shows each look's dress code and palette under its card, and posts the Choice with those facts to the stylist.
The page gives the stylist 25 s and then says it is out of reach, so it never waits forever.
The UI text is Brazilian Portuguese.
