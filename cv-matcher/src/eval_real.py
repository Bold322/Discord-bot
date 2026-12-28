"""Сургасан model-ийг хүн гараар label хийсэн бодит data (SkillSpan) дээр үнэлж, жишээ алдааг хэвлэнэ."""

import json
import random
import sys

import sentencepiece as spm
import torch

from baseline import build_patterns, dict_extract
from common import predict_spans
from encoder import SkillTagger
from skills import SKILLS

path = sys.argv[1] if len(sys.argv) > 1 else "data/real/skillspan_labeled.jsonl"
device = "mps" if torch.backends.mps.is_available() else "cpu"
sp = spm.SentencePieceProcessor(model_file="tokenizers/cv_bpe.model")
c = torch.load("checkpoints/skill_tagger.pt", map_location=device)
model = SkillTagger(**c["config"]).to(device)
model.load_state_dict(c["model_state_dict"])

rows = [json.loads(l) for l in open(path, encoding="utf-8")]
gold = [set(map(tuple, r["spans"])) for r in rows]
texts = [r["text"] for r in rows]


def score(preds):
    tp = sum(len(g & p) for g, p in zip(gold, preds))
    fp = sum(len(p - g) for g, p in zip(gold, preds))
    fn = sum(len(g - p) for g, p in zip(gold, preds))
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    return prec, rec, (2 * prec * rec / (prec + rec) if prec + rec else 0.0)


model_pred = [set(p) for p in predict_spans(model, sp, texts, device)]
patterns = build_patterns(list(SKILLS))  # baseline-д бүх 55 skill-ийг өгнө
dict_pred = [set(dict_extract(t, patterns)) for t in texts]

print(f"{len(rows)} өгүүлбэр, {sum(map(len, gold))} gold skill\n")
print(f"{'':14s} {'precision':>9s} {'recall':>7s} {'F1':>6s}")
for name, preds in [("model", model_pred), ("толь (55)", dict_pred)]:
    p, r, f = score(preds)
    print(f"{name:14s} {p:9.3f} {r:7.3f} {f:6.3f}")

random.seed(0)
print("\nЖишээ алдаа:")
for i in random.sample([i for i in range(len(rows)) if gold[i] != model_pred[i]], 8):
    t = texts[i]
    print(f"\n  {t[:160]}")
    print("    gold:", [t[s:e] for s, e in sorted(gold[i])])
    print("    pred:", [t[s:e] for s, e in sorted(model_pred[i])])
