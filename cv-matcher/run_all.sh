#!/usr/bin/env bash
# Pipeline-ийг бүхэлд нь ажиллуулна: data → tokenizer → MLM pretrain → fine-tune (pretrain-гүй ба pretrain-тэй) → харьцуулалт.
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONPATH=src PYTHONWARNINGS=ignore
PY=.venv/bin/python

$PY src/make_data.py | tail -1
$PY src/train_tokenizer.py 2>&1 | grep -E '^(Tokenizer|Vocab)'
$PY src/pretrain.py | tee pretrain.log
$PY src/train.py | tee train_scratch.log
cp checkpoints/skill_tagger.pt checkpoints/skill_tagger_scratch.pt
$PY src/train.py checkpoints/pretrained.pt | tee train_pretrained.log

echo; echo "=== pretrain-гүй ==="; tail -7 train_scratch.log
echo; echo "=== pretrain-тэй ==="; tail -7 train_pretrained.log
