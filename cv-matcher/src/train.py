"""SkillTagger-ийг synthetic + бодит (SkillSpan) data дээр 0-ээс сургаж, бодит dev F1-ээр checkpoint сонгоод, бодит test дээр толь бичигтэй харьцуулна."""

import json
import random
import sys
import time
from pathlib import Path

import sentencepiece as spm
import torch

from baseline import build_patterns, dict_extract
from common import TAG2ID, TAGS, encode_words, pad_batch, predict_spans, split_words, tag_words
from encoder import SkillTagger
from skills import SKILLS, TRAIN_SKILLS

torch.manual_seed(42)
random.seed(42)

batch_size = 64
block_size = 192
max_iters = 4000
eval_interval = 400
learning_rate = 3e-4
# batch-ийн бүрэлдэхүүн: synthetic / SkillSpan (англи, бодит) / zangia (монгол, бодит)
mix = {"syn": 0.4, "skillspan": 0.4, "zangia": 0.2}

device = "mps" if torch.backends.mps.is_available() else "cpu"
print("Device:", device)

sp = spm.SentencePieceProcessor(model_file="tokenizers/cv_bpe.model")


def read(path, split=None):
    rows = [json.loads(l) for l in open(path, encoding="utf-8")]
    return [r for r in rows if split is None or r.get("split") == split]


def prepare(rows):
    for r in rows:
        words = split_words(r["text"])
        tags = tag_words(words, r["spans"])
        r["ids"], r["labels"], _ = encode_words(
            sp, [w for w, _, _ in words], [TAG2ID[t] for t in tags], block_size
        )
        r["spans"] = [tuple(s) for s in r["spans"]]
    return [r for r in rows if r["ids"]]


REAL = "data/real/skillspan_labeled.jsonl"
syn_train = prepare(read("data/train.jsonl"))
syn_val = prepare(read("data/val.jsonl"))
syn_test = prepare(read("data/test_unseen.jsonl"))
real_train = prepare(read(REAL, "train"))
real_dev = prepare(read(REAL, "dev"))
real_test = prepare(read(REAL, "test"))
ZANGIA = "data/real/zangia_labeled.jsonl"
mn_train = prepare(read(ZANGIA, "dev"))  # монгол бодит data бага тул dev-ийг сургалтад ашиглана
mn_test = prepare(read(ZANGIA, "test"))
print(f"synthetic {len(syn_train)} | SkillSpan train/dev/test {len(real_train)}/{len(real_dev)}/{len(real_test)} | "
      f"zangia train/test {len(mn_train)}/{len(mn_test)}")


def get_batch():
    pools = {"syn": syn_train, "skillspan": real_train, "zangia": mn_train}
    names = random.choices(list(mix), weights=list(mix.values()), k=batch_size)
    rows = [random.choice(pools[n]) for n in names]
    return pad_batch([r["ids"] for r in rows], sp.pad_id(), device, [r["labels"] for r in rows])


def f1(rows, preds):
    """Entity-level F1: skill-ийг эхлэл, төгсгөлийн хамт яг зөв олсон бол л зөвд тооцно."""
    tp = fp = fn = 0
    for r, pred in zip(rows, preds):
        g, p = set(r["spans"]), set(pred)
        tp += len(g & p)
        fp += len(p - g)
        fn += len(g - p)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    return prec, rec, (2 * prec * rec / (prec + rec) if prec + rec else 0.0)


def model_f1(rows):
    return f1(rows, predict_spans(model, sp, [r["text"] for r in rows], device))


config = {
    "vocab_size": sp.get_piece_size(),
    "num_tags": len(TAGS),
    "n_embd": 128,
    "num_heads": 4,
    "n_layer": 4,
    "block_size": block_size,
    "dropout": 0.1,
}
model = SkillTagger(**config).to(device)
# Аргумент өгвөл pretrain хийсэн жинг ачаална. tag_head-ийн хэмжээ өөр тул түүнийг шинээр эхлүүлнэ.
init = sys.argv[1] if len(sys.argv) > 1 else None
if init:
    pre = torch.load(init, map_location=device)["model_state_dict"]
    pre = {k: v for k, v in pre.items() if not k.startswith("tag_head")}
    print("Pretrained:", init, "| шинээр эхэлсэн:", model.load_state_dict(pre, strict=False).missing_keys)
print("Parameters:", sum(p.numel() for p in model.parameters()))
optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate)

Path("checkpoints").mkdir(exist_ok=True)
best_f1, start = -1.0, time.time()

for step in range(max_iters + 1):

    if step % eval_interval == 0:
        # Test-ийг энд ХАРАХГҮЙ. Checkpoint-ийг бодит dev-ээр сонгоно.
        dev_f1 = model_f1(real_dev)[2]
        syn_f1 = model_f1(syn_val)[2]
        print(f"Step {step:4d} | loss {loss.item() if step else float('nan'):.4f} | "
              f"real dev F1 {dev_f1:.3f} | synth val F1 {syn_f1:.3f} | {time.time() - start:.0f}s")
        if dev_f1 > best_f1:
            best_f1 = dev_f1
            torch.save({"model_state_dict": model.state_dict(), "config": config, "step": step,
                        "dev_f1": dev_f1}, "checkpoints/skill_tagger.pt")
        model.train()

    if step == max_iters:
        break

    x, mask, y = get_batch()
    _, loss = model(x, mask, y)
    optimizer.zero_grad(set_to_none=True)
    loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
    optimizer.step()


# Эцсийн үнэлгээ: best checkpoint vs толь бичиг
ckpt = torch.load("checkpoints/skill_tagger.pt", map_location=device)
model.load_state_dict(ckpt["model_state_dict"])

print(f"\nBest checkpoint: step {ckpt['step']}")
print(f"{'':30s} {'precision':>9s} {'recall':>7s} {'F1':>6s}")
for name, rows, known in [
    ("synthetic test (шинэ skill)", syn_test, TRAIN_SKILLS),
    ("REAL test (SkillSpan, англи)", real_test, list(SKILLS)),
    ("REAL test (zangia, монгол)", mn_test, list(SKILLS)),
]:
    patterns = build_patterns(known)
    pm = model_f1(rows)
    pb = f1(rows, [dict_extract(r["text"], patterns) for r in rows])
    print(f"{'model  ' + name:30s} {pm[0]:9.3f} {pm[1]:7.3f} {pm[2]:6.3f}")
    print(f"{'толь   ' + name:30s} {pb[0]:9.3f} {pb[1]:7.3f} {pb[2]:6.3f}")
