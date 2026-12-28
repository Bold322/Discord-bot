"""Текстийг үг болгон хуваах, BIO tag, subword encode, padding, таамаглал. train болон extract хоёулаа үүнийг ашиглана."""

import re

import torch

L = "A-Za-zА-Яа-яЁёӨөҮү0-9"
# "Node.js", "C++", "C#", "CI/CD" нэг үг болно; "Python-ийг" -> "Python", "-", "ийг"
WORD_RE = re.compile(rf"[{L}]+(?:[./][{L}]+|[+#]+)*|\S")

TAGS = ["O", "B-SKILL", "I-SKILL"]
TAG2ID = {t: i for i, t in enumerate(TAGS)}


def split_words(text):
    return [(m.group(), m.start(), m.end()) for m in WORD_RE.finditer(text)]


def tag_words(words, spans):
    tags = []
    for _, ws, we in words:
        tag = "O"
        for s, e in spans:
            if ws >= s and we <= e:
                tag = "B-SKILL" if ws == s else "I-SKILL"
                break
        tags.append(tag)
    return tags


def encode_words(sp, words, tag_ids=None, block_size=192):
    """Үг бүрийг BPE-ээр хуваана. Label-ийг зөвхөн эхний subtoken-д өгч, бусдыг -100 (loss тооцохгүй) болгоно."""
    ids, labels, firsts = [], [], []
    for i, w in enumerate(words):
        # Zero-width space гэх мэт тэмдэгтийг tokenizer устгаад [] буцаадаг. Үг ба label-ийн тоо зөрөхгүйн тулд <unk> тавина.
        pieces = sp.encode(w) or [sp.unk_id()]
        if len(ids) + len(pieces) > block_size:
            break
        firsts.append(len(ids))
        ids.extend(pieces)
        if tag_ids is not None:
            labels.extend([tag_ids[i]] + [-100] * (len(pieces) - 1))
    return ids, labels, firsts


def spans_from_tags(words, tags):
    spans, cur = [], None
    for (_, s, e), t in zip(words, tags):
        if t == "B-SKILL" or (t == "I-SKILL" and cur is None):
            if cur:
                spans.append(tuple(cur))
            cur = [s, e]
        elif t == "I-SKILL":
            cur[1] = e
        else:
            if cur:
                spans.append(tuple(cur))
            cur = None
    if cur:
        spans.append(tuple(cur))
    return spans


def pad_batch(seqs, pad_id, device, label_seqs=None):
    T = max(1, max(len(s) for s in seqs))
    x = torch.full((len(seqs), T), pad_id, dtype=torch.long)
    mask = torch.zeros((len(seqs), T), dtype=torch.long)
    y = torch.full((len(seqs), T), -100, dtype=torch.long)
    for i, s in enumerate(seqs):
        x[i, :len(s)] = torch.tensor(s, dtype=torch.long)
        mask[i, :len(s)] = 1
        if label_seqs is not None:
            y[i, :len(s)] = torch.tensor(label_seqs[i], dtype=torch.long)
    return x.to(device), mask.to(device), y.to(device)


@torch.no_grad()
def predict_spans(model, sp, texts, device, batch_size=128):
    """Текст бүрээс skill-ийн (start, end) char span-уудыг буцаана."""
    model.eval()
    out = []
    for i in range(0, len(texts), batch_size):
        enc = []
        for t in texts[i:i + batch_size]:
            words = split_words(t)
            ids, _, firsts = encode_words(sp, [w for w, _, _ in words], block_size=model.block_size)
            enc.append((words, ids, firsts))
        x, mask, _ = pad_batch([ids for _, ids, _ in enc], sp.pad_id(), device)
        logits, _ = model(x, mask)
        pred = logits.argmax(-1).cpu()
        for b, (words, _, firsts) in enumerate(enc):
            tags = [TAGS[pred[b, p]] for p in firsts] + ["O"] * (len(words) - len(firsts))
            out.append(spans_from_tags(words, tags))
    return out
