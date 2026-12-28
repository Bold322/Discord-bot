"""Label-гүй текст дээр encoder-ийг Masked Language Modeling (BERT-ийн арга)-аар урьдчилан сургана: token-уудын 15%-ийг нууж, буцааж таалгана."""

import json
import random
import time
from pathlib import Path

import sentencepiece as spm
import torch

from common import encode_words, pad_batch, split_words
from encoder import SkillTagger

torch.manual_seed(42)
random.seed(42)

batch_size = 64
block_size = 192
max_iters = 6000
eval_interval = 500
learning_rate = 5e-4

device = "mps" if torch.backends.mps.is_available() else "cpu"
sp = spm.SentencePieceProcessor(model_file="tokenizers/cv_bpe.model")
V, PAD, MASK = sp.get_piece_size(), sp.pad_id(), sp.piece_to_id("<mask>")


def texts(path, keep=lambda r: True):
    if not Path(path).exists():
        return []
    return [r["text"] for r in map(json.loads, open(path, encoding="utf-8")) if keep(r)]


# Label хэрэггүй. Гэхдээ dev/test-ийг энд ч оруулахгүй (оруулбал үнэлгээ бохирдоно).
syn = texts("data/train.jsonl")
corpus = (
    random.sample(syn, 8000)  # synthetic хэт олон тул бодит текстийг дарахгүйн тулд хасна
    + texts("data/real/skillspan_labeled.jsonl", lambda r: r["split"] == "train")
    + texts("data/real/resume_sentences.jsonl")
    + texts("data/real/zangia_labeled.jsonl", lambda r: r["split"] == "dev")
)
seqs = [encode_words(sp, [w for w, _, _ in split_words(t)], block_size=block_size)[0] for t in corpus]
seqs = [s for s in seqs if len(s) >= 4]
random.shuffle(seqs)
n_val = len(seqs) // 20
val_seqs, train_seqs = seqs[:n_val], seqs[n_val:]
print(f"Device: {device} | train {len(train_seqs)} | val {len(val_seqs)} өгүүлбэр")


def mask_batch(batch):
    """BERT-ийн дүрэм: сонгосон 15%-ийн 80%-ийг <mask>, 10%-ийг санамсаргүй token болгоно, 10%-ийг хэвээр үлдээнэ."""
    x, att, _ = pad_batch(batch, PAD, "cpu")
    y = torch.full_like(x, -100)
    sel = (torch.rand(x.shape) < 0.15) & (att == 1)
    y[sel] = x[sel]
    r = torch.rand(x.shape)
    x[sel & (r < 0.8)] = MASK
    rnd = sel & (r >= 0.8) & (r < 0.9)
    x[rnd] = torch.randint(4, V, (int(rnd.sum()),))
    return x.to(device), att.to(device), y.to(device)


# Fine-tune хийх model-той яг ижил бүтэцтэй. Зөвхөн head-ийн гаралт tag биш, vocab_size хэмжээтэй.
config = {"vocab_size": V, "num_tags": V, "n_embd": 128, "num_heads": 4, "n_layer": 4,
          "block_size": block_size, "dropout": 0.1}
model = SkillTagger(**config).to(device)
optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate)


@torch.no_grad()
def evaluate():
    model.eval()
    losses, correct, total = [], 0, 0
    for i in range(0, len(val_seqs), 128):
        x, att, y = mask_batch(val_seqs[i:i + 128])
        logits, loss = model(x, att, y)
        losses.append(loss.item())
        m = y != -100
        correct += (logits.argmax(-1)[m] == y[m]).sum().item()
        total += m.sum().item()
    model.train()
    return sum(losses) / len(losses), correct / total


@torch.no_grad()
def fill_mask(text):
    """<mask>-ийн байранд model-ийн таамагласан эхний 5 token-ийг харуулна."""
    model.eval()
    ids = []
    for w, _, _ in split_words(text.replace("<mask>", " MASKTOKEN ")):
        ids += [MASK] if w == "MASKTOKEN" else sp.encode(w)
    x = torch.tensor([ids], device=device)
    logits, _ = model(x, torch.ones_like(x))
    pos = ids.index(MASK)
    top = logits[0, pos].topk(5).indices.tolist()
    model.train()
    return [sp.id_to_piece(t) for t in top]


Path("checkpoints").mkdir(exist_ok=True)
best, start = float("inf"), time.time()
for step in range(max_iters + 1):
    if step % eval_interval == 0:
        vl, acc = evaluate()
        print(f"Step {step:4d} | val MLM loss {vl:.3f} | masked token accuracy {acc:.1%} | {time.time() - start:.0f}s")
        if vl < best:
            best = vl
            torch.save({"model_state_dict": model.state_dict(), "config": config, "step": step},
                       "checkpoints/pretrained.pt")
    if step == max_iters:
        break
    x, att, y = mask_batch(random.sample(train_seqs, batch_size))
    _, loss = model(x, att, y)
    optimizer.zero_grad(set_to_none=True)
    loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
    optimizer.step()

model.load_state_dict(torch.load("checkpoints/pretrained.pt", map_location=device)["model_state_dict"])
print("\nFill-mask жишээ (model хэлийг хэр сурсныг харуулна):")
for t in ["Python ашиглан 5 <mask> ажилласан.", "Experience with Docker and <mask> is a plus.",
          "SQL, PostgreSQL, <mask> өгөгдлийн сантай ажиллах", "Must have 3+ <mask> of experience."]:
    print(f"  {t:55s} -> {fill_mask(t)}")
