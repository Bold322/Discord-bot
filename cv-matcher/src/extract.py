"""Сургасан model-оор урт CV/зараас skill гаргана. Өгүүлбэр бүрээс туршлагын жил болон "давуу тал" эсэхийг тодорхойлно."""

import re

import sentencepiece as spm
import torch

from common import predict_spans
from encoder import SkillTagger
from skills import normalize

YEARS_RE = re.compile(r"(\d+)\s*\+?\s*(?:жил|years?|yrs?)", re.IGNORECASE)
OPTIONAL_RE = re.compile(r"давуу тал|nice to have|a plus|preferred|\bplus\b", re.IGNORECASE)


def split_sentences(text):
    out = []
    for line in text.splitlines():
        out += [s.strip() for s in re.split(r"(?<=[.!?;])\s+", line) if s.strip()]
    return out


class SkillExtractor:

    def __init__(self, ckpt="checkpoints/skill_tagger.pt", tokenizer="tokenizers/cv_bpe.model"):
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.sp = spm.SentencePieceProcessor(model_file=tokenizer)
        c = torch.load(ckpt, map_location=self.device)
        self.model = SkillTagger(**c["config"]).to(self.device)
        self.model.load_state_dict(c["model_state_dict"])
        self.model.eval()

    def extract(self, text):
        sents = split_sentences(text)
        results = []
        for sent, spans in zip(sents, predict_spans(self.model, self.sp, sents, self.device)):
            years = [int(m.group(1)) for m in YEARS_RE.finditer(sent)]
            for s, e in spans:
                results.append({
                    "skill": normalize(sent[s:e]),
                    "raw": sent[s:e],
                    "years": max(years) if years else None,
                    "optional": bool(OPTIONAL_RE.search(sent)),
                })
        return results


if __name__ == "__main__":
    import sys
    ext = SkillExtractor()
    for r in ext.extract(open(sys.argv[1], encoding="utf-8").read()):
        print(r)
