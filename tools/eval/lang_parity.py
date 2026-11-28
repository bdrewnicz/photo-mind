"""Polish vs English search parity on an indexed library (no labels needed).

English queries work well, so each English query's ranking is the reference; we measure
how closely the Polish translation reproduces it under different text-encoder setups.

  uv run --project backend python tools/eval/lang_parity.py \
      --db ~/.local/share/PhotoMind/photomind.db --models ~/.cache/photomind-dev/models \
      --extra ~/.cache/pmtmp/siglip-fp

Metrics per variant (mean over query pairs):
  ov5   overlap of PL top-5 with EN top-5 (1.0 = identical)
  rho   Spearman correlation of PL vs EN scores over all photos
  topS  mean top cosine score (calibration: PL tends to score lower)
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

PAIRS = [
    ("airplane", "samolot"),
    ("food on a plate", "jedzenie na talerzu"),
    ("a dog", "pies"),
    ("a car interior", "wnętrze samochodu"),
    ("the sea", "morze"),
    ("a beach", "plaża"),
    ("a boat", "łódź"),
    ("sunset", "zachód słońca"),
    ("a restaurant", "restauracja"),
    ("a selfie of two people", "selfie dwóch osób"),
    ("sunglasses", "okulary przeciwsłoneczne"),
    ("a city street", "ulica w mieście"),
    ("a glass of beer", "szklanka piwa"),
    ("mountains", "góry"),
    ("a woman wearing glasses", "kobieta w okularach"),
    ("a man with a beard", "mężczyzna z brodą"),
    ("night", "noc"),
    ("a building", "budynek"),
    ("trees and nature", "drzewa i przyroda"),
    ("a screenshot", "zrzut ekranu"),
]


def load_images(db: Path) -> np.ndarray:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = conn.execute("SELECT vec FROM image_embeddings ORDER BY photo_id").fetchall()
    m = np.stack([np.frombuffer(r[0], dtype="<f2").astype(np.float32) for r in rows])
    return m / np.linalg.norm(m, axis=1, keepdims=True)


class TextEnc:
    def __init__(self, model: Path, tokenizer: Path) -> None:
        self.tok = Tokenizer.from_file(str(tokenizer))
        self.tok.enable_truncation(64)
        self.tok.enable_padding(length=64, pad_id=0, pad_token="<pad>")
        self.sess = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])

    def __call__(self, texts: list[str]) -> np.ndarray:
        ids = np.array(
            [e.ids for e in self.tok.encode_batch([t.lower() for t in texts])],
            dtype=np.int64,
        )
        out = np.asarray(
            self.sess.run(["pooler_output"], {"input_ids": ids})[0], dtype=np.float32
        )
        return out / np.linalg.norm(out, axis=1, keepdims=True)


def query_vec(enc: TextEnc, q: str, templates: list[str]) -> np.ndarray:
    v = enc([t.format(q) for t in templates]).mean(axis=0)
    return v / np.linalg.norm(v)


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    ra, rb = np.argsort(np.argsort(a)), np.argsort(np.argsort(b))
    return float(np.corrcoef(ra, rb)[0, 1])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--models", type=Path, required=True)
    ap.add_argument(
        "--extra", type=Path, help="dir with text_model.onnx / text_model_fp16.onnx"
    )
    args = ap.parse_args()
    imgs = load_images(args.db.expanduser())
    sig = args.models.expanduser() / "siglip2-b16-256"
    tok = sig / "tokenizer.json"
    encoders: dict[str, TextEnc] = {}
    if (sig / "text_model_int8.onnx").exists():
        encoders["int8"] = TextEnc(sig / "text_model_int8.onnx", tok)
    encoders["fp16-installed"] = TextEnc(sig / "text_model_fp16.onnx", tok)
    if args.extra:
        for name, f in (("fp32", "text_model.onnx"), ("fp16", "text_model_fp16.onnx")):
            p = args.extra.expanduser() / f
            if p.exists():
                encoders[name] = TextEnc(p, tok)

    en_tpl = ["{}", "a photo of {}"]
    variants: dict[str, tuple[str, list[str]]] = {}
    for name in encoders:
        variants[f"{name} | EN template (current)"] = (name, ["{}", "a photo of {}"])
        variants[f"{name} | no template"] = (name, ["{}"])
        variants[f"{name} | PL template"] = (name, ["{}", "zdjęcie: {}"])

    ref_name = "fp32" if "fp32" in encoders else "fp16-installed"
    ref_enc = encoders[ref_name]
    print(
        f"{len(imgs)} photos, {len(PAIRS)} query pairs; reference = EN with {ref_name}\n"
    )
    print(f"{'variant':38s} {'ov5':>5s} {'rho':>5s} {'topS':>6s} {'EN topS':>8s}")
    en_scores = {en: imgs @ query_vec(ref_enc, en, en_tpl) for en, _ in PAIRS}
    for vname, (ename, tpls) in variants.items():
        enc = encoders[ename]
        ov, rho, tops = [], [], []
        for en, pl in PAIRS:
            s_en = en_scores[en]
            s_pl = imgs @ query_vec(enc, pl, tpls)
            top_en, top_pl = set(np.argsort(-s_en)[:5]), set(np.argsort(-s_pl)[:5])
            ov.append(len(top_en & top_pl) / 5)
            rho.append(spearman(s_en, s_pl))
            tops.append(s_pl.max())
        en_top = np.mean([s.max() for s in en_scores.values()])
        print(
            f"{vname:38s} {np.mean(ov):5.2f} {np.mean(rho):5.2f} {np.mean(tops):6.3f} {en_top:8.3f}"
        )

    # Per-query detail for the current setup, worst first
    print("\nper-query (installed fp16, current templates): ov5, rho")
    detail: list[tuple[float, float, str]] = []
    cur = encoders["fp16-installed"]
    for en, pl in PAIRS:
        s_pl = imgs @ query_vec(cur, pl, en_tpl)
        s_en = en_scores[en]
        o = len(set(np.argsort(-s_en)[:5]) & set(np.argsort(-s_pl)[:5])) / 5
        detail.append((o, spearman(s_en, s_pl), f"{pl} / {en}"))
    for o, r, label in sorted(detail):
        print(f"  {o:4.2f} {r:5.2f}  {label}")


if __name__ == "__main__":
    main()
