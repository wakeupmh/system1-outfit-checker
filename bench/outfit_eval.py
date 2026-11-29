"""Score a small labelled image set with one model and check that it ranks outfits.

    python bench/outfit_eval.py d1        [--model LiquidAI/d1-2B]
    python bench/outfit_eval.py decider   [--model StrandsAgents/strands-decider-E2B-gemma4-v2-2611]
    python bench/outfit_eval.py siglip    [--model google/siglip2-base-patch16-224]

    python bench/outfit_eval.py decider --dir ~/webcam   # your own photos
    python bench/outfit_eval.py decider --webcam         # stock photos degraded to webcam quality

Groups, lowest first: none (no outfit in view), lounge (pyjamas, gym), plain (basics), styled.
labels.csv names each image's group. With --dir, the group is the file name up to the first
underscore, e.g. lounge_1.jpg, plain_1.jpg, styled_1.jpg. Pass: group means rise in that order
and AUC(styled vs the rest) >= 0.85. Prints per-image level (0-4), seconds, and a summary.
"""
import argparse, base64, csv, io, json, statistics, sys, time, urllib.request
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from decider.questions import OUTFIT as QUESTION

CACHE = ROOT / "bench" / ".images"
FIRST_ROWS = "https://datasets-server.huggingface.co/first-rows?dataset={}&config=default&split={}"
HF_SOURCES = {  # source name -> (dataset, split, image column)
    "fashionpedia": ("detection-datasets/fashionpedia", "val", "image"),
    "deepfashion": ("SaffalPoosh/deepFashion-with-masks", "train", "images"),
}


GROUPS = ("none", "lounge", "plain", "styled")


def load_dir(folder):
    out = []
    for path in sorted(Path(folder).expanduser().iterdir()):
        group = path.stem.split("_")[0]
        if path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp") or group not in GROUPS:
            continue
        im = Image.open(path).convert("RGB")
        im.thumbnail((512, 512))
        out.append((path.name, group, im))
    if not out:
        sys.exit(f"no images named <group>_*.jpg with group in {GROUPS} under {folder}")
    return out


def webcam(im):
    """Degrade a photo toward a laptop webcam frame: the whole photo in a 640x480 frame on a wall-coloured
    background, soft focus, dim light, heavy JPEG."""
    from PIL import ImageEnhance, ImageFilter
    im = im.copy()
    im.thumbnail((640, 480))
    frame = Image.new("RGB", (640, 480), (176, 168, 156))
    frame.paste(im, ((640 - im.width) // 2, (480 - im.height) // 2))
    im = frame.filter(ImageFilter.GaussianBlur(1.2))
    im = ImageEnhance.Brightness(im).enhance(0.75)
    im = ImageEnhance.Color(im).enhance(0.85)
    buf = io.BytesIO(); im.save(buf, "JPEG", quality=35)
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")


_hf_rows = {}


def fetch(source, id_):
    """Path of a stock image in the cache, downloaded on first use."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{source}_{id_}.jpg"
    if not path.exists():
        if source == "coco":
            url = f"http://images.cocodataset.org/val2017/{id_}.jpg"
        else:
            dataset, split, col = HF_SOURCES[source]
            if source not in _hf_rows:
                _hf_rows[source] = json.load(urllib.request.urlopen(FIRST_ROWS.format(dataset, split)))["rows"]
            img = _hf_rows[source][int(id_)]["row"][col]
            url = img["src"] if isinstance(img, dict) else img
        urllib.request.urlretrieve(url, path)
    return path


def load_images(labels):
    out = []
    for r in csv.DictReader(open(labels)):
        path = fetch(r["source"], r["id"])
        im = Image.open(path).convert("RGB")
        im.thumbnail((512, 512))
        out.append((f"{r['source']}_{r['id']}", r["group"], im))
    return out


def jpeg_b64(im):
    buf = io.BytesIO(); im.save(buf, "JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode()


def _resolve_device(device):
    if device != "auto":
        return device
    import torch
    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def d1_scorer(model_id, device="auto"):
    import torch
    from transformers import AutoModel
    dev = _resolve_device(device)
    m = AutoModel.from_pretrained(model_id, trust_remote_code=True, dtype=torch.float32).to(dev)
    def score(im):
        with torch.inference_mode():
            p = m.system_one(None, {"outfit": QUESTION}, [im])["answers"]["outfit"]["probabilities"]
        p = [float(v) for v in (p.values() if isinstance(p, dict) else p)]
        return sum(i * v for i, v in enumerate(p))
    return score


def decider_scorer(model_id, device="auto"):
    from strands_decider.cli import resolve_device
    from strands_decider.core import Request
    from strands_decider.decision import load_decision_engine
    resolved = resolve_device(None if device == "auto" else device)
    eng = load_decision_engine(model_id, device=resolved, dtype="bfloat16")
    def score(im):
        req = Request.model_validate({"state": "A webcam photo.", "images": [jpeg_b64(im)],
                                      "questions": {"outfit": QUESTION}})
        return float(eng.evaluate(req).model_dump()["answers"]["outfit"]["score"])
    return score


def siglip_scorer(model_id, device="auto"):
    import torch
    from transformers import AutoModel, AutoProcessor
    dev = _resolve_device(device)
    m = AutoModel.from_pretrained(model_id).to(dev).eval(); proc = AutoProcessor.from_pretrained(model_id)
    prompts = ["a photo with no person, or a person in pajamas or gym clothes",
               "a photo of a person in plain everyday basics",
               "a photo of a person in a neat, matching casual outfit",
               "a photo of a person in a stylish, put-together outfit",
               "a photo of a person in a striking high-fashion outfit"]
    def score(im):
        x = proc(text=prompts, images=im, padding="max_length", max_length=64, return_tensors="pt")
        x = {k: v.to(dev) for k, v in x.items()}
        with torch.inference_mode():
            p = m(**x).logits_per_image.softmax(-1)[0].tolist()
        return sum(i * v for i, v in enumerate(p))
    return score


def auc(pos, neg):
    pairs = [(p > n) + 0.5 * (p == n) for p in pos for n in neg]
    return sum(pairs) / len(pairs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["d1", "decider", "siglip"])
    ap.add_argument("--model")
    ap.add_argument("--labels", default=str(ROOT / "bench" / "labels.csv"))
    ap.add_argument("--dir", help="folder of your own photos named <group>_*.jpg")
    ap.add_argument("--webcam", action="store_true", help="degrade images toward webcam frames first")
    ap.add_argument("--threads", type=int, help="CPU threads, to estimate smaller machines")
    ap.add_argument("--device", default="auto", choices=["auto", "mps", "cuda", "cpu"],
                    help="device to run on (default: auto)")
    a = ap.parse_args()
    if a.threads:
        import torch
        torch.set_num_threads(a.threads)
    default = {"d1": "LiquidAI/d1-2B", "decider": "StrandsAgents/strands-decider-E2B-gemma4-v2-2611",
               "siglip": "google/siglip2-base-patch16-224"}[a.kind]
    model_id = a.model or default
    images = load_dir(a.dir) if a.dir else load_images(a.labels)
    if a.webcam:
        images = [(name, group, webcam(im)) for name, group, im in images]
    t = time.perf_counter()
    score = {"d1": d1_scorer, "decider": decider_scorer, "siglip": siglip_scorer}[a.kind](model_id, a.device)
    print(f"model {model_id}  load {time.perf_counter() - t:.1f}s", flush=True)
    score(images[0][2])  # warm-up
    res, times = {}, []
    for name, group, im in images:
        t = time.perf_counter(); s = score(im); dt = time.perf_counter() - t
        times.append(dt); res.setdefault(group, []).append(s)
        print(f"{dt:6.2f}s  {group:6s} {name:22s} level {s:.2f}", flush=True)
    means = {g: statistics.mean(v) for g, v in res.items()}
    rest = [s for g, v in res.items() if g != "styled" for s in v]
    order = [g for g in GROUPS if g in means]
    if "styled" in res and rest:
        a_ = auc(res["styled"], rest)
        auc_str = f"  AUC(styled vs rest) {a_:.2f}"
        ok = all(means[x] < means[y] for x, y in zip(order, order[1:])) and a_ >= 0.85
    else:
        auc_str = "  AUC(styled vs rest) n/a"
        ok = len(order) >= 2 and all(means[x] < means[y] for x, y in zip(order, order[1:]))
    print("means " + "  ".join(f"{g} {means[g]:.2f}" for g in order)
          + f"{auc_str}  median {statistics.median(times):.2f}s/frame"
          f"  -> {'PASS' if ok else 'FAIL'}")


if __name__ == "__main__":
    main()
