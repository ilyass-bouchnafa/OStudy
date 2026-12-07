"""
evaluation/ocr_bench.py

Compares OCR engines on scanned pages whose exact text was written by hand
(evaluation/ocr_reference.jsonl). Each engine runs in its own process, so its
memory is measured alone.

    python -m evaluation.ocr_bench                      # all engines
    python -m evaluation.ocr_bench --engines rapidocr_v5_latin,doctr

Measures, per engine:
  - cer: character error rate, in reading order (lower is better);
  - word_recall: share of the reference words found anywhere on the page,
    the measure that matters for search (order does not matter for it);
  - word_recall_no_accents: the same, accents ignored (accent errors only);
  - word_precision: share of the words read that are on the page (noise);
  - seconds per page, model loading time, peak memory of the process.
Result: evaluation/runs/<date>_ocr_bench.json (with the text read per page).
"""

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path

REFERENCE = Path("evaluation/ocr_reference.jsonl")
RUNS = Path("evaluation/runs")
RENDER_SCALE = 3          # 216 dpi
ENGINES = ("rapidocr_v5_latin", "rapidocr_v5_latin_tight", "rapidocr_v6_small", "rapidocr_v6_small_tight", "doctr")
# "_tight": narrower detection boxes (unclip_ratio 1.3 instead of 1.6). With the
# default, boxes of closely spaced lines overlap and a whole paragraph is read
# as gibberish, then dropped (seen on Cours Final p.5).


# ─── Text comparison ──────────────────────────────────────

def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip()


def _fold(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", word) if unicodedata.category(c) != "Mn")


def words(text: str) -> list[str]:
    return re.findall(r"\w+", normalize(text).lower())


def _overlap(ref: list[str], hyp: list[str]) -> int:
    return sum((Counter(ref) & Counter(hyp)).values())


def score(reference: str, read: str) -> dict:
    from rapidfuzz.distance import Levenshtein
    ref, hyp = normalize(reference), normalize(read)
    ref_words, hyp_words = words(reference), words(read)
    common = _overlap(ref_words, hyp_words)
    return {
        "cer": round(Levenshtein.distance(ref, hyp) / max(len(ref), 1), 4),
        "word_recall": round(common / max(len(ref_words), 1), 4),
        "word_recall_no_accents": round(_overlap([_fold(w) for w in ref_words], [_fold(w) for w in hyp_words])
                                        / max(len(ref_words), 1), 4),
        "word_precision": round(common / max(len(hyp_words), 1), 4),
    }


# ─── Engines (each in a worker process) ───────────────────

def _load(engine: str):
    """Returns read(image) -> list of (text, confidence)."""
    if engine.startswith("rapidocr"):
        from rapidocr import RapidOCR
        from rapidocr.utils.typings import LangRec, ModelType, OCRVersion
        if engine.startswith("rapidocr_v5_latin"):
            params = {"Det.ocr_version": OCRVersion.PPOCRV5, "Det.model_type": ModelType.MOBILE,
                      "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE,
                      "Rec.lang_type": LangRec.LATIN}
        else:
            params = {"Det.ocr_version": OCRVersion.PPOCRV6, "Det.model_type": ModelType.SMALL,
                      "Det.lang_type": "fr",
                      "Rec.ocr_version": OCRVersion.PPOCRV6, "Rec.model_type": ModelType.SMALL,
                      "Rec.lang_type": "fr"}
        if engine.endswith("_tight"):
            params["Det.unclip_ratio"] = 1.3
        ocr = RapidOCR(params=params)

        def read(image):
            import numpy as np
            out = ocr(np.array(image))
            return list(zip(out.txts or (), (float(s) for s in (out.scores or ())), strict=True))
        return read

    if engine == "doctr":
        import numpy as np
        from doctr.models import ocr_predictor
        predictor = ocr_predictor(pretrained=True)

        def read(image):
            page = predictor([np.array(image)]).pages[0]
            lines = []
            for block in page.blocks:
                for line in block.lines:
                    if line.words:
                        lines.append((" ".join(w.value for w in line.words),
                                      sum(w.confidence for w in line.words) / len(line.words)))
            return lines
        return read
    raise ValueError(f"unknown engine: {engine}")


def _render(items: list[dict]):
    import pypdfium2 as pdfium
    from src.config import DRIVE_CACHE_DIR
    for item in items:
        cached = sorted(glob.glob(os.path.join(DRIVE_CACHE_DIR, f"{item['drive_id']}_*.bin")), key=os.path.getmtime)
        if not cached:
            raise FileNotFoundError(f"{item['file']} is not in the local Drive cache")
        pdf = pdfium.PdfDocument(cached[-1])
        yield item, pdf[item["page"] - 1].render(scale=RENDER_SCALE).to_pil().convert("RGB")


def worker(engine: str) -> dict:
    import psutil
    items = [json.loads(line) for line in REFERENCE.read_text(encoding="utf-8").splitlines() if line.strip()]
    pages = list(_render(items))
    started = time.perf_counter()
    read = _load(engine)
    load_s = time.perf_counter() - started
    read(pages[0][1])                      # warm-up, not timed
    results = []
    for item, image in pages:
        t = time.perf_counter()
        lines = read(image)
        seconds = time.perf_counter() - t
        text = "\n".join(t for t, _ in lines)
        results.append({"file": item["file"], "page": item["page"], "kind": item["kind"], "seconds": round(seconds, 2),
                        **score(item["text"], text), "lines": [[t, round(c, 3)] for t, c in lines]})
    info = psutil.Process().memory_info()
    peak = getattr(info, "peak_wset", None) or info.rss
    return {"engine": engine, "load_seconds": round(load_s, 2), "peak_memory_mb": round(peak / 2**20), "pages": results}


# ─── Driver ───────────────────────────────────────────────

def summarize(run: dict) -> dict:
    pages = run["pages"]
    mean = lambda key: round(sum(p[key] for p in pages) / len(pages), 4)  # noqa: E731
    return {"cer": mean("cer"), "word_recall": mean("word_recall"),
            "word_recall_no_accents": mean("word_recall_no_accents"), "word_precision": mean("word_precision"),
            "seconds_per_page": mean("seconds"), "load_seconds": run["load_seconds"],
            "peak_memory_mb": run["peak_memory_mb"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engines", default=",".join(ENGINES))
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args.worker)))          # ASCII: the console may not be UTF-8
        return

    runs = {}
    for engine in args.engines.split(","):
        print(f"{engine}…", flush=True)
        done = subprocess.run([sys.executable, "-m", "evaluation.ocr_bench", "--worker", engine],
                              capture_output=True, text=True, encoding="utf-8")
        if done.returncode:
            print(done.stderr[-2000:])
            runs[engine] = {"error": done.stderr[-2000:]}
            continue
        run = json.loads(done.stdout.strip().splitlines()[-1])
        run["summary"] = summarize(run)
        runs[engine] = run

    print(f"\n{'engine':20} {'CER':>6} {'words':>6} {'no acc.':>7} {'noise':>6} {'s/page':>7} {'load s':>7} {'MB':>6}")
    for engine, run in runs.items():
        if "error" in run:
            print(f"{engine:20} failed")
            continue
        s = run["summary"]
        print(f"{engine:20} {s['cer']:6.3f} {s['word_recall']:6.3f} {s['word_recall_no_accents']:7.3f} "
              f"{1 - s['word_precision']:6.3f} {s['seconds_per_page']:7.2f} {s['load_seconds']:7.1f} {s['peak_memory_mb']:6}")
        for p in run["pages"]:
            print(f"   p.{p['page']:<3} {p['kind'][:30]:30} CER {p['cer']:.3f}  words {p['word_recall']:.3f}  {p['seconds']:.1f}s")

    RUNS.mkdir(exist_ok=True)
    out = RUNS / f"{datetime.now():%Y-%m-%d_%H%M}_ocr_bench.json"
    out.write_text(json.dumps({"render_scale": RENDER_SCALE, "reference": str(REFERENCE), "runs": runs},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nResults: {out}")


if __name__ == "__main__":
    main()
