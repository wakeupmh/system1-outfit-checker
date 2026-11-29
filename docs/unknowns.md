# Unknowns register

Run on 2026-11-26, updated the same day. Each row is VERIFIED, NOT VERIFIED or INCONCLUSIVE, with its evidence.
Model numbers come from `bench/outfit_eval.py` on 4 CPU threads (no GPU in this environment), except the Mac
section, which ran on the presenter's MacBook Air M4.
Cloud facts come from the linked docs.

## Model results

Labelled set: 8 images with no outfit, 5 with sport or plain clothes, 9 styled fashion photos.
Pass: mean(none) < mean(plain) < mean(styled) and AUC(styled vs rest) >= 0.85.

| Model | none | plain | styled | AUC | CPU s/frame | Peak RAM | Result |
|---|---|---|---|---|---|---|---|
| Strands Decider E2B v2 (Gemma 4), bf16 | 0.67 | 1.57 | 2.95 | 1.00 | 2.52 | 5.0 GB | PASS |
| d1-2B, fp32 | 1.00 | 1.97 | 2.87 | 1.00 | 2.76 | not measured | PASS |
| SigLIP2 base zero-shot, fp32 | 0.69 | 0.66 | 3.02 | 0.97 | 0.24 | not measured | FAIL, none and plain tie |
| d1-omni-600M, fp32 | about 3 for every image | | | | 1.1 to 1.8 | | FAIL |

### Same-studio check

In the set above every styled image is a fashion photo and every other image is a COCO snapshot, so a
model could pass by detecting photo style. `bench/labels_same_studio.csv` holds 12 DeepFashion studio
photos with the same background and light: 6 plain outfits and 6 styled ones, labelled by eye.

| Model | plain | styled | AUC | CPU s/frame |
|---|---|---|---|---|
| Strands Decider E2B v2, 4 threads | 2.02 | 2.60 | 1.00 | 2.62 |
| Strands Decider E2B v2, 2 threads | 2.03 | 2.60 | 1.00 | 4.30 |
| d1-2B, 4 threads | 2.16 | 2.77 | 1.00 | 3.89 |
| SigLIP2 base | 1.28 | 2.16 | 0.94 | 0.24 |

All four rank the outfits, so photo style does not explain the first result. The gap between plain and
styled is about 0.6 of a level, which the page must stretch. Webcam frames of one person in three
outfits remain the final check.

### Webcam-quality proxy

`--webcam` puts each photo whole into a 640x480 frame on a wall-coloured background, then blurs it, dims
it and saves it as JPEG quality 35. Same models, same labels, 4 CPU threads:

| Model, set | Clean | Webcam-quality | AUC (styled vs rest) |
|---|---|---|---|
| Decider E2B v2, same studio | plain 2.02, styled 2.60 | plain 1.77, styled 2.51 | 0.97, one pair swapped |
| Decider E2B v2, mixed set | none 0.67, plain 1.57, styled 2.95 | none 0.60, plain 1.26, styled 2.60 | 1.00 |
| SigLIP2 base, same studio | plain 1.28, styled 2.16 | plain 1.27, styled 2.42 | 0.97 |
| SigLIP2 base, mixed set | none 0.69, plain 0.66, styled 3.02 | none 0.30, plain 0.34, styled 2.89 | 1.00 |

All four pass. Degrading the frames lowers scores a little but keeps plain and styled apart; the
same-studio gap for the decider grew from 0.58 to 0.74 levels. With the current stretch
(`LEVEL_LO` 0.5, `LEVEL_HI` 3.2) a plain outfit reads about 47 and a styled one about 74.

Decider took 5.5 to 6.2 s per frame here against 2.6 s on the 512 px images, likely because a 640x480
frame gives it more image to read (inferred, not measured). The app caps frames at 512 px.

These are still stock photos. Real webcam photos of the presenter (`--dir`) remain the final check.

### Two real phone photos

Two phone photos sent by the presenter, not committed: an athleisure outfit (track jacket, cap) and a
casual pastel one (floral jacket, wide trousers). Different people, one photo each, so a first signal only.

| Model | Athleisure | Pastel casual | Order |
|---|---|---|---|
| Decider E2B v2, as shot | 1.47 | 1.65 | right, 0.18 apart |
| Decider E2B v2, `--webcam` | 0.92 | 1.72 | right, 0.80 apart |
| SigLIP2 base | 2.33 | 1.09 | reversed |

- Through the whole app the meter read 37 and 43, and the facts were right: `athleisure`/`neutral` and
  `casual`/`pastel`.
- Real photos landed about one level below the stock styled photos (1.5 to 1.7 against 2.5 to 3.0). With
  `LEVEL_HI` 3.2 a good real outfit may never pass about 50 on the meter; recalibrate from presenter photos.
- SigLIP2 reversed the pair, so it is not a fallback for the score.

### The choose flow in a browser, real model, CPU

`dev/rehearse.js` drives Escolher o look in Chromium against `DECIDER_MOCK=0 dev/run.sh`:

| Occasion | Pick | Fits (tank / blazer / dress) | Margin | Model time |
|---|---|---|---|---|
| Jantar romântico | blazer | 34 / 100 / 60 | 0.81 | 34.1 s |
| Corrida no parque | plain tank | 60 / 0 / 0 | 0.97 | 28.3 s |

Through `curl` alone the same decisions take 13 to 16 s. With Chromium on the same 4 cores (camera stream
and animations at about 70% of a core) the model got about 2.2 cores and took twice as long. A laptop with
more cores, or Apple MPS (now picked automatically), should do better. The Mac is measured next.

### The choose flow on the presenter's Mac, real model, Apple MPS

MacBook Air (Mac16,12), Apple M4 with 4 performance and 6 efficiency cores, 16 GB of memory, macOS 26.6.2.
Python 3.14.6, torch 2.15.0, strands-decider 0.4.0. PyTorch picks `mps` by itself and reports a
`recommended_max_memory()` of 12.71 GB.

`dev/rehearse.js` against `DECIDER_MOCK=0 dev/run.sh`, stock trio, before and after `/choose` went from five
questions per look to the fit and `person`:

| Occasion | Pick | Fits (tank / blazer / dress) | Margin | In the browser, 5 questions | In the browser, fit and person |
|---|---|---|---|---|---|
| Jantar romântico | blazer | 31 / 100 / 62 | 0.81 | 49.6 s, the first decision after the load | 18.4 s, also the first |
| Corrida no parque | plain tank | 58 / 0 / 0 | 0.94 | 14.0 s | 7.8 s |

`REHEARSAL OK` both times, with the picks of the CPU run, fits within 3 points and margins within 0.03.
Through the front door with `curl`, 3 runs each:

| Request | 5 questions | Fit and person |
|---|---|---|
| 3 looks | 12.6 to 19.2 s | 6.3 s |
| 2 looks | 10.1 to 13.4 s | 4.2 s |
| `/facts` for 3 photos | not needed | 8.1 to 8.3 s |
| One `/score` | 7.4 to 7.8 s | 4.1 to 4.5 s |

The five-question numbers come from a Mac with Cursor and another agent session open and swap at 11.8 GB, the
others from a quieter one, so that table overstates the gain. The next one is measured within one load.

What one look costs, timed in one process with the decider's own engine and questions, median of 3 runs after
a warm-up run:

| Questions in the request | Quiet Mac, 512x512 | Quiet Mac, 512x288 | Loaded Mac, 512x512 | Loaded Mac, 512x288 |
|---|---|---|---|---|
| The fit alone, one pass | 1.7 s | 1.7 s | 3.18 s | 2.55 s |
| The fit and `person`, two passes | 2.1 s | 2.1 s | 4.16 s | |
| All 5, two passes | 3.3 s | 3.9 s | 4.15 s | 4.50 s |

- All of them give the same level, to 2 decimals.
- Time goes by pass through the model, and a pass with several questions costs more the more it carries: on a
  quiet Mac `person` beside the fit costs 0.3 s and the three other facts 1.2 to 1.8 s more. Under memory
  pressure the two-pass requests all cost the same, 4.15 s. A smaller photo saves little: the fit alone still
  takes 2.41 s on 256 px photos and 2.66 s at 384 px. Smaller photos do change the level (blazer 2.68 at 512 px,
  2.36 at 384 px, 2.06 at 256 px), so the page keeps sending 512 px.
- The load takes 29 to 62 s once the weights are cached on a quiet Mac, about 88 s with the machine loaded. The
  first call after it takes 17 s (57 s loaded) and the next ones about 2 s, so the first decision in the browser
  costs about 18 s. New image shapes later cost nothing visible (5.0 s and 4.5 s).
- With the model on MPS the process holds 10.73 GB. Loaded with the Podman VM (4.33 GB), Chrome and Cursor
  open, the Mac ran out of memory and macOS killed idle system daemons, twice
  (`JetsamEvent-2026-11-26-170105` and `-170126` in `/Library/Logs/DiagnosticReports`). No user process was
  killed. With Podman stopped and Chrome closed, the same load caused no kill. Close other apps before a
  Plan B run.
- CPU is no fallback on this Mac. In bf16 on 4 threads a 3-image request took 122.5 s and 149.4 s (machine
  under load), and float32 weights would be about 20 GB, more than the Mac has.

**`person` stays in `/choose`.** Asked for its fit alone, the eight stock photos with no outfit in them
(`bench/labels.csv`, group none) are not held back. How many of them score above fit 25, and the highest level
among them:

| Way of asking | Dinner date | Morning run |
|---|---|---|
| The fit alone | 7 of 8, level 2.18 (fit 86) | 4 of 8, level 1.62 (fit 51) |
| The fit and `person` | 2 of 8, level 1.81 (fit 63) | 2 of 8, level 1.52 (fit 45) |
| The fit with "If no outfit is visible, pick the lowest level." added | 3 of 8, level 1.38 (fit 36) | 1 of 8, level 1.50 (fit 44) |

With `person`, the six photos with nobody in them score 0. The other two show a person (0.69 to 0.85), which
the first design let through as well: a plain tank and one of them tie for a morning run at level 1.5, and one
of them beats a blazer. The extra sentence holds back less and moves real looks by up to 0.2 of a level (the
dress 1.58 to 1.78 for a dinner date), so the wording stays as it is.

`bench/choice_eval.py --device mps` takes 2.5 minutes on the Mac. On its CPU the same table's rows took 122 to
149 s each, with the machine loaded. Asking one `choice` question over all three looks gives the same winner in
4 of 6 orders for each occasion, and slot 1 wins 8 of the 12 orders. Each look scored alone picks the blazer
for a dinner date (1.43 / 2.73 / 1.88, margin 0.85, in 7.4 s) and the plain tank for a morning run
(2.33 / 0.90 / 0.89, margin 1.43, in 6.5 s).

## Register

| # | Unknown | Verdict | Evidence |
|---|---|---|---|
| M1 | Decider E2B v2 accepts images | VERIFIED | Ran 22 images through `images` field |
| M2 | Decider E2B v2 judges outfits although v2 is trained on text only (model card) | VERIFIED on both labelled sets and their webcam-quality versions, INCONCLUSIVE on real webcam frames | Tables above |
| M3 | Decider E2B v2 fits a 24 GB L4 | VERIFIED | Deployed on `ml.g6.xlarge` (24 GB L4) in `us-east-1` on 2026-11-29 (`decider:883443058`, `decider_memory_mb = 128`, C17). Inference component reached `InService` in 6 min 8 s; inside the container, fetching 13 HF files took 51 s and loading weights reached `decider ready: StrandsAgents/strands-decider-E2B-gemma4-v2-2611 on cuda` in 57 s total, with first `/ping` 200 four seconds later |
| M4 | Decider E2B v2 image latency on L4 | VERIFIED | `ml.g6.xlarge` in `us-east-1`, called from the presenter's Mac on 2026-11-29. `/score` (208 KB JPEG): 818.7 ms server-side on call 1 (2.09 s round-trip), then 266.6 ms and 257.2 ms on calls 2 and 3 (1.64 s and 1.50 s round-trip). Full 3-look `/choose` in Chromium against the hosted page (`BASE=<hosting url> node dev/rehearse.js`, `REHEARSAL OK`): **0.5 s** model time, 1.9 s in the browser for Jantar romântico (pick B, fits 30 / 100 / 65, margin 0.8) and 2.4 s for Corrida no parque (pick A, fits 59 / 0 / 0, margin 0.97) |
| M5 | Scores use the full 0 to 4 range | NOT VERIFIED | Both decision models stay between about 0.2 and 3.3. The page needs a linear stretch |
| M6 | SigLIP2 in the browser can drive the meter alone | NOT VERIFIED | Ranks stock styled photos well, cannot separate no person from plain clothes, and reversed a real pair of phone photos |
| M7 | Decider on CPU is fast enough for a live meter | NOT VERIFIED | 4.30 s at 2 threads, 2.62 s at 4. Fit: 0.94 s serial plus 6.7 s parallel, so about 2.0 s at Lambda's 6 vCPU (x86 estimate). On the Mac, 4.1 to 4.5 s per `/score` on MPS (7.4 to 7.8 s with the machine loaded), so the meter moves about every 4 s |
| M8 | Decider E2B v2 runs on the presenter's Mac over Apple MPS | VERIFIED | MacBook Air M4, 16 GB: `decider ready: StrandsAgents/strands-decider-E2B-gemma4-v2-2611 on mps`, 10.73 GB resident against a 12.71 GB MPS limit, `REHEARSAL OK` with the CPU picks. Other apps must be closed: with Podman, Chrome and Cursor open, macOS ran out of memory at load and killed idle system daemons twice |
| M9 | A 3-look decision on the Mac is fast enough for the talk | VERIFIED with the fit and `person` | 6.3 s of model time for 3 looks and 4.2 s for 2, 7.8 s in the browser, against 12.6 to 19.2 s with five questions. Like for like on a quiet Mac, a look costs 2.1 s with the fit and `person` against 3.3 s with all five (3.9 s on webcam-shaped frames). `/choose` asks the fit and `person`; `/facts` answers the other three facts when the stylist is asked (8.1 to 8.3 s for 3 photos). The first decision after a load is M10 |
| M10 | The first decision after a load | VERIFIED, slow once | 17 s for the first call on a quiet Mac, 57 s with it loaded, so the first decision in the browser takes 18.4 s (49.6 s with five questions). New image shapes afterwards cost nothing visible. Run one decision before the talk |
| M11 | Asking only the fit would let a photo with nobody in it win | VERIFIED, so `/choose` also asks `person` | The eight stock photos with no outfit reach level 2.18 and fit 86 for a dinner date, and one ties with a real look for a morning run. With `person` six of them score 0. Two show a person and still rank by fit, as in the first design. Table above |
| M12 | The real decider and the real stylist run together on the Mac | VERIFIED, with the memory to itself | MacBook Air M4, 16 GB, Chrome and Cursor closed and the Podman machine stopped, 2026-11-28: `dev/run.sh` with `DECIDER_MOCK=0 STYLIST_MOCK=0`, the model on MPS in 97 s, then `REHEARSAL OK` and the talk's flow in the browser, `TOGETHER OK`. The first decision after the load took 32.7 s, so run one before the talk. A 3-look decision then took 8.3 to 8.6 s to the reveal, the model 6.8 to 8.3 s of it. "Por quê?" pressed 5 s after the first reveal took 10.9 s: 8.2 s of `/facts` for 3 looks, then 2.5 s for the stylist. Pressed on the second occasion, with the facts in hand, it took 1.3 s. Both replies came from `gemini-3.5-flash-lite`, in Portuguese. The load put 10.2 GB into swap for a moment, which took 11 GB of disk with 21 GB free before it. With Chrome open the run refused to start at 5.2 GB of free pages; with it closed it started at 7.4 GB, and macOS swaps the rest |
| C1 | SageMaker scale-to-zero holds requests while at zero | NOT VERIFIED | "any attempts to invoke the endpoint will produce an error" [docs](https://docs.aws.amazon.com/sagemaker/latest/dg/endpoint-auto-scaling-zero-instances.html) |
| C2 | Scale up from zero is automatic | NOT VERIFIED | Needs a StepScaling policy and a CloudWatch alarm on `NoCapacityInvocationFailures`, plus MinInstanceCount 0. Same docs |
| C3 | Time to scale up from zero | VERIFIED (from 0 copies) | Measured on 2026-11-29 on `ml.g6.xlarge` in `us-east-1`: `make sleep` reported `cold` in 20 s (2 min 46 s for the component update to settle at `InService` with 0 copies). A `/score` call while `cold` returned `503 {"state": "cold"}` and left `make status` at `cold`. `make warm` from 0 copies (with the endpoint's instance still warm before Managed Instance Scaling scaled it down) reached `{"state": "live"} 200` in **194 s (3 min 14 s)**; initial component creation took 6 min 8 s. Budget ~6–8 min when waking from 0 instances before the talk |
| C4 | GPU quota for ml.g6.xlarge endpoints on the account | VERIFIED | 1 in `us-east-1` on the presenter's personal account, read on 2026-11-28 with `aws service-quotas list-service-quotas --service-code sagemaker` (quota `L-D470D954`). `ml.g5.xlarge` is 1 there too |
| C5 | ml.g6.xlarge price and region | VERIFIED | Public AWS Price List, SageMaker Hosting per hour: us-east-1 and us-west-2 $1.1267, eu-west-1 $1.2578, eu-central-1 $1.409, sa-east-1 $1.9152. ml.g5.xlarge us-east-1 $1.408 |
| C6 | AWS credits cover SageMaker | VERIFIED unless the credit lists eligible services | [AWS credits terms](https://aws.amazon.com/awscredits/) |
| C7 | AWS credits cover Hugging Face endpoints via Marketplace | NOT VERIFIED | Marketplace excluded "unless authorized by us". Same page |
| C8 | Lambda function URL works with only `lambda:InvokeFunctionUrl` | VERIFIED on the presenter's account: Lambda adds both | A public URL (`NONE`) makes Lambda add two statements itself, `FunctionURLAllowPublicAccess` for `lambda:InvokeFunctionUrl` and `FunctionURLAllowInvokeAction` for `lambda:InvokeFunction`, which new URLs also need [docs](https://docs.aws.amazon.com/lambda/latest/dg/urls-auth.html). Terraform's own `FunctionURLAllowPublicAccess` then met `409`, "The statement id provided already exists", and aws 6.74.0 retried it for 5 minutes, because its create always calls AddPermission (`internal/service/lambda/permission.go`, read there). So Terraform adds only `FunctionURLInvokeAllowPublicAccess`. From the hosted page in Chromium on 2026-11-28: `GET /status` 200 and `POST /choose` 503 `cold`, with the GPU off |
| C9 | Lambda request and response fit | VERIFIED | 6 MB each, frames are about 50 KB [limits](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html) |
| C10 | SageMaker custom container contract | VERIFIED | Port 8080, `/ping` and `/invocations`, `/ping` must pass within 8 minutes, model answers within 60 s [docs](https://docs.aws.amazon.com/sagemaker/latest/dg/your-algorithms-inference-code.html) |
| C11 | AWS credentials in this cloud session work | VERIFIED on the presenter's personal account | In the first session `sts get-caller-identity` returned InvalidClientTokenId. The company profiles on the Mac are SSO and are not for this project. Since 2026-11-28 a dedicated IAM user with AdministratorAccess reaches the personal account under the `personal` profile, so every command runs with `AWS_PROFILE=personal`. M3, M4 and C3 verified on 2026-11-29 |
| C12 | The GPU decider image builds and serves | VERIFIED without a GPU | `decider/` built on `pytorch/pytorch:2.9.1-cuda12.8-cudnn9-runtime` keeps `torch 2.9.1+cu128` (12.9 GB). Run as `docker run <image> serve`: score, choose, facts and a 400 answer; the real model on CPU picks the blazer for jantar and the tank for corrida |
| C13 | The front door zip runs in the Lambda runtime | VERIFIED | `dev/lambda_check.py` (also in CI) runs frontdoor/ as infra/frontdoor.tf zips it in `public.ecr.aws/lambda/python:3.13`: payload 2.0 with base64 bodies, both keys, preflight. Init about 80 ms. A handler importing a module the runtime lacks fails the check |
| C14 | The personal account can host this stack next to other work | VERIFIED | Other projects' functions, buckets and a container repository already exist in `us-east-1`. None shares this stack's `outfit` prefix, and `make down` removes only what is in this stack's state, so it leaves them alone |
| C15 | The front door can reserve 4 concurrent executions | NOT VERIFIED, unlikely | The account's Lambda limit for concurrent executions is 10 in `us-east-1`, and `docs/deploy.md` says such accounts reject any reservation. Set `frontdoor_concurrency = -1` in `infra/terraform.tfvars`. The front door then shares those 10 with the other work; the demo needs 1 |
| C16 | The decider image can be built on the presenter's Mac | NO, not with 20 GB free | Read from the registry on 2026-11-28: the base image is 4.45 GB to download and 12.9 GB once unpacked, and Podman keeps both until the push, about 18 GB. The Mac had 20 GB free, and the rest of its caches belong to other work. So Terraform creates a CodeBuild project, and `make decider-image-cloud` builds the commit the tree is on, on an amd64 machine there: 6 min 30 s start to finish, the 4.41 GB layer pulled in 45 s, 4.52 GB pushed to ECR as tag `883443058`, `linux/amd64`, 8.2 GB by Docker's own count. The target's first run had three faults, all its own: it read the build id under the wrong name, asked for a `wait` command this CLI does not have, and combined two log options that cannot go together. The build itself ran on regardless. Run again through the repaired target on a throwaway tag, it started, polled and printed `CodeBuild: SUCCEEDED` with exit 0, in 2 min 33 s since the layers were already in ECR: that is what a rebuild after a small change takes |
| C17 | SageMaker inference component host memory reservation on `ml.g6.xlarge` | VERIFIED: 128 MB works; 8192 MB and 1024 MB refused | On 2026-11-29, `ml.g6.xlarge` (16 GiB host RAM) refused `min_memory_required_in_mb` at 8192 MB, 4096 MB and 1024 MB within ~40 s ("There is not enough memory available for this Inference Component"), with no container logs created. Setting `decider_memory_mb = 128` (a placement reservation, not a container memory cap) passed placement and brought `outfit-decider` to `InService` cleanly (M3, M4) |
| G1 | Gemini free tier keeps inputs private | NO | The free tier's content is "used to improve our products" and the paid tier's is not [pricing](https://aistudio.google.com/docs/pricing), read on 2026-11-28. Send text only |
| G2 | Gemini free tier rate limits | VERIFIED for flash-lite | Not on the price page. Hit on purpose on 2026-11-28: the 429 names `GenerateRequestsPerMinutePerProjectPerModel-FreeTier = 15` and asks for a retry after 56 s. The first 14 of a burst answered, and at 10 a minute 12 of 12 did. A limit per day was not reached |
| G3 | Cloud Run runs without a billing account | NO | The free tier is counted per billing account, so one is needed even inside it [pricing](https://cloud.google.com/run/pricing). A service at zero instances costs nothing |
| G4 | Firebase Hosting needs a billing account | NOT VERIFIED (no account needed) | Spark: 10 GB storage, 360 MB per day [pricing](https://firebase.google.com/pricing) |
| G5 | ADK deploys to Cloud Run with an API key and no Vertex AI | VERIFIED from source, not deployed | google-adk 2.15.1 `deployers/_cloud_run_deployer.py` sets `GOOGLE_GENAI_USE_ENTERPRISE=1` unless overridden. Deploy with `--env GOOGLE_GENAI_USE_ENTERPRISE=0 --env GOOGLE_API_KEY=...` |
| G6 | What the Google side costs at demo traffic | ESTIMATED at $0 | Free per billing account each month, read on 2026-11-28: 2,500 [Cloud Build](https://cloud.google.com/build/pricing) minutes, 0.5 GiB of [Artifact Registry](https://cloud.google.com/artifact-registry/pricing), 6 [secret versions](https://cloud.google.com/secret-manager/pricing), and 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million requests on [Cloud Run](https://cloud.google.com/run/pricing) at `us-central1` prices. This stack should use a few build-minutes a deploy, one secret version and a few vCPU-seconds a stylist call, none measured yet. Past that: $0.006 a build-minute, $0.10 a GiB-month, $0.06 a secret version a month. Gemini's flash-lite models are $0.10 to $0.30 a million input tokens and $0.40 to $2.50 a million output tokens when paid, so a stylist call of about 500 tokens in and 100 out is under a cent. Whether linking billing moves the key off the free tier is not on the page. The GPU on AWS is the cost that matters |
| G7 | The Gemini key can make calls | VERIFIED on the free tier, with a flash-lite model | With a free-tier key, one request per model, three rounds on 2026-11-28: `gemini-3.5-flash-lite`, `gemini-flash-lite-latest` and `gemini-3.1-flash-lite` answered every time in 0.5 to 1.3 s; `gemini-3.5-flash` to `3.7-flash` answered `503 UNAVAILABLE`, "high demand"; `gemini-flash-latest`, the first default, and `3.8-flash` gave no reply in 40 s. The reply names the version that answered: `gemini-flash-lite-latest` is
`gemini-3.5-flash-lite`, the default under another name, so the fallback is `gemini-3.1-flash-lite`, the only other
lite model that answered there. `gemini-2.5-flash` and its lite model are "no longer available to new users". Of 30 stylist-sized requests the median was 0.9 s. The misses were the rate limit (G2), and on `3.1-flash-lite` four silences past 20 s. So the stylist defaults to `gemini-3.5-flash-lite`. Through the whole stylist, four sample decisions answered in 0.7 to 1.7 s with good Portuguese. Given the labels as identifiers, it quoted `smart_casual` on screen, so they now go in in Portuguese. In one near-tie reply it called the facts "limited" although they were there |
| G8 | The stylist fails fast when Gemini does not answer | VERIFIED by tests | It did not: on a 503 the Google client retried for about 3.5 minutes before a 500, and the page had no timeout. Now `/style` waits `STYLIST_TIMEOUT_S` (20) and then answers 200 with a flagged plain reading of the numbers, and the page gives up on the stylist at 25 s. Seen with the real key on 2026-11-28: with `gemini-flash-latest` the fallback came at 20.0 s, and with a retired model in 0.5 s. The stylist first asks the next model, `gemini-3.1-flash-lite`, when the one before gives nothing in its share of
the time, 10 s. Seen with the real key and the first model made to hang: three of four decisions got the second
model's words in 4.3 to 13.1 s, and one got the numbers at 20 s. With both hanging, the numbers came at 8 and 14
s. The tests cover a late, a refusing and a silent model, the hand-over, and the browser check the fallback's look |
| G9 | IPv6 on the presenter's network reaches the internet | NO, bypassed on the Mac | The router gives the Mac an IPv6 address and route, and nothing reaches Google over it (100% loss), while the same request takes 0.2 s over IPv4. Python's `urllib` tried the IPv6 addresses first and took 320 s for the model list. Browsers fall back by themselves. Since 2026-11-28 the Wi-Fi service on the Mac has IPv6 set to link-local, with `networksetup -setv6LinkLocal Wi-Fi` and no admin password (`docs/deploy.md`, "When every Google request hangs"). Then the resolver returned 8 IPv4 addresses and no IPv6 ones, a plain Python request to the same host took 0.23 s, and `gcloud info --run-diagnostics`, which had sat on its first check for 60 s, passed in 5 s. Before the change the `gcloud-cli` cask sat at its installer script for 8 minutes, at 0% CPU, and finished once IPv6 was out of the way. The setting is on the service and not on this network, so it should hold at the venue, not checked there |
| G10 | A Gemini key stays on the free tier when its project has a billing account | NO | On the presenter's account, 2026-11-28: the project the billing account is linked to shows Tier 1 and "No credits" in [AI Studio](https://ai.studio/projects), and every flash model answered `402 RESOURCE_EXHAUSTED`, "Your prepayment credits are depleted". The project without a billing account shows Free tier and works. So the key comes from the project without billing, and can: a key works from any project. The stylist sends only numbers and short labels, which the free tier may use to improve products (G1) |
| G11 | A second stylist on AWS (Bedrock), for when all of Gemini refuses | POSSIBLE, not built | `amazon.nova-micro-v1:0` answered an 11-token request from the presenter's account on 2026-11-28, so model access is already granted; Nova Lite and Nova 2 Lite are listed there too. Missing: a credential for the stylist on Cloud Run (an IAM access key in Secret Manager, or a role it assumes through identity federation), `boto3` in its image, the call, Terraform and tests. AWS also runs the decider and Google hosts the page, so this covers Gemini refusing, not a cloud being down |
| G12 | The presenter's Mac has what `make up` needs | PARTLY VERIFIED | Installed on 2026-11-28: Terraform 1.17.2 from `brew install hashicorp/tap/terraform`, because Homebrew 7.0.17's core list has no `terraform`; Google Cloud CLI 594.0.1, cask `gcloud-cli`; firebase-tools 15.37.0 from `npm install -g`, 626 packages on Node 25.1.0; and a three-line `docker` wrapper around Podman 5.6.2 (`exec podman "$@"`), because the core list has no `podman-docker` either (`docs/deploy.md`, prerequisites 6 and 7). Checked: `make validate` passes there, with google and google-beta 8.12.0, aws 6.74.0, archive 2.8.1 and random 3.9.1, each signed by HashiCorp; through the wrapper an `amd64` container reports `x86_64` and `login --password-stdin` is taken; `firebase login:list` crashed once right after the install, and not in three reruns. `npm audit` of 15.37.0 lists 15 moderate advisories and none high or critical, all in the CLI's dependencies (`@google-cloud/pubsub`, `@opentelemetry/core`, `gaxios`, `glob`, `minimatch`, `rimraf`, `uuid`), and its only fix is a downgrade to 13.11.2. Of the 626 packages one, `superstatic@10.0.0`, declares Node 20, 22 and 24 only, which npm warns about. Where each download comes from: the Terraform formula pins the arm64 zip on `releases.hashicorp.com` with its sha256, the `gcloud-cli` cask is `homebrew/cask` and downloads `dl.google.com` with its sha256, and the five providers are pinned in `infra/.terraform.lock.hcl`. No advisory database beyond `npm audit` could be queried from this environment, so the Terraform, gcloud and Podman versions have no advisory check. Podman 5.6.2 is the presenter's own install, a bottle from 2025-11-03, while Homebrew's formula is at 6.2.1. It was not upgraded: a major upgrade may need the Podman machine rebuilt, and that holds images of other work. Not run on the Mac yet: the 12.9 GB decider image through Podman. Run there since, with `AWS_PROFILE=personal`: `make plan`, `make up` without the GPU, `gcloud builds submit` and `firebase deploy` (G13 to G16) |
| G13 | Terraform can turn on the stack's Google services in a new project | NO, not without the Cloud Resource Manager API | First `make up` on the presenter's project, 2026-11-28: the six `google_project_service` resources got their services on, then each failed at "reading or editing" with `403`, "Cloud Resource Manager API has not been used in project before or it is disabled". A new project does not have `cloudresourcemanager.googleapis.com` on, and the provider reads through it. `gcloud services enable cloudresourcemanager.googleapis.com` took 2 s and the rerun passed the step in 4 s. Since then Terraform turns it on first and the other services wait for it. That order is not tested on a fresh project, only here after the by-hand step |
| G14 | Cloud Build can build the stylist with the project's default service account | NO | First `make up`: `gcloud builds submit` answered `INVALID_ARGUMENT: could not resolve source: 403 <number>-compute@developer.gserviceaccount.com does not have storage.objects.get access`. That account is the project's only service account and has no role. Since then Terraform creates `outfit-cloudbuild` with `roles/cloudbuild.builds.builder`, which covers the source bucket, the build log and Artifact Registry, and `make up` passes it to `gcloud builds submit --service-account projects/<project>/serviceAccounts/<email>`; given the bare email, the call is refused, "Failed to parse resource name". The build then pushed the image. A rerun that rebuilds the stylist and the page takes 2 min 08 s |
| G15 | The stylist's `/healthz` reaches its container on Cloud Run | NO | On the deployed service, 2026-11-28: `GET /healthz` gets Google's own 404 page in 0.1 s, with GET, HEAD, POST, HTTP/1.1 and HTTP/2, and nothing in the container's log. `/health`, `/HEALTHZ`, `/healthz/` and `/docs` all reach it. So the page's wake-up call and `make warm` never reached the stylist. A thread on [Google's developers forum](https://discuss.google.dev/t/cloud-run-returns-google-404-despite-healthy-service-requests-never-reach-container/408830) describes the same and was cured by a `/health` endpoint; Google states no cause there. Since then the stylist serves both paths, and the page and `make warm` call `/health`: from the hosted page in Chromium it answered 200 and the container logged it |
| G16 | The stylist's start from zero eats into the 25 s the page waits | MEASURED: 10.6 s from zero, 1.1 s warm | Cloud Run in `us-central1`, 1 vCPU and 512 MiB with idle CPU on, asked from the presenter's Mac on 2026-11-28. Cloud Run stopped the service after about 10 idle minutes. The first `/style` after that took 10.6 s end to end and still came from the model: 7 s until the container answered at all, then 2.9 s for the model on a just-started instance. The two calls after it took 1.08 s each, 0.7 to 0.8 s of that in the container. After 8 idle minutes, with the instance still up, the first took 3.7 s. So the wake-up call at DECIDIR buys the decider's whole working time, and `make warm` before the talk makes "Por quê?" a warm call |
| G17 | The stylist answers in Portuguese | YES for a Choice, NO for one verdict | `CHOICE_INSTRUCTION`, behind the talk's main demo, is in Portuguese and says "Responda em português do Brasil". `INSTRUCTION`, behind the meter page's "Por quê?", is in English and names no language. On Cloud Run on 2026-11-28 every choice reply came in Portuguese (3 of 3) and every verdict reply in English (6 of 6). Whether the meter page should speak Portuguese too is the presenter's call |
| G18 | The stylist names the winning look the way the page does | NO | The page crowns "VITÓRIA DO B" and labels looks A, B and C. `describe_choice` hands the stylist "Look 1", "Look 2" and "Escolhido: look 2 de 3", so on the Mac on 2026-11-28 both replies said "o look 2" and "o look 1". The plain fallback, written in code, says "o look B". Either the stylist gets the letters or the page gets numbers; the presenter's call |

## What changes in the design

1. Decider E2B v2 is the model. It passed and it is Apache-2.0 on Gemma 4. d1-2B is the fallback.
2. A pure Lambda path exists. 5 GB peak RAM fits Lambda's 10 GB, and about 2 s per verdict at 6 vCPU is too
   slow for the live needle but fine as a verdict every few seconds. At $0.0000166667 per GB-second, a 2 s
   verdict at 10 GB costs about $0.00033, so 1,000 verdicts cost about $0.33. The weights (10.3 GB) exceed the 10 GB container
   image and `/tmp` limits, so they load from EFS. SigLIP2 in the browser moves the needle between verdicts.
3. The GPU path (SageMaker scale-to-zero) needs a quota check first, a warm-up step, and a Lambda that turns
   the error at zero into a "warming up" reply.
4. The page needs a linear stretch of the 0 to 4 level onto 0 to 100.
5. The stylist must receive text only, and Cloud Run needs a billing account even at $0.
6. On the Mac, Plan B runs on MPS only, with other apps closed, and the first decision after a load is slow
   once (18 s), so run one before the talk. `/choose` asks the fit and `person`, and `/facts` answers the other
   three facts when the stylist is asked (M9, M11).
7. The stylist asks a flash-lite model, hands over to a second one after 10 s, and after 20 s answers with the
   numbers, because the free tier's full flash models never answered and the client retries for minutes (G2, G7, G8).
