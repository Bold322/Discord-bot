"""Synthetic болон бодит (SkillSpan train, resume, zangia) текст дээр SentencePiece BPE tokenizer сургана. Label хэрэггүй тул бүх текстийг ашиглана."""

import json
from pathlib import Path

import sentencepiece as spm

Path("tokenizers").mkdir(exist_ok=True)

lines = Path("data/corpus.txt").read_text(encoding="utf-8").splitlines()
for path, keep in [
    ("data/real/skillspan_labeled.jsonl", lambda r: r.get("split") == "train"),  # dev/test-ийг tokenizer-т ч оруулахгүй
    ("data/real/resume_sentences.jsonl", lambda r: True),
    ("data/real/zangia_labeled.jsonl", lambda r: r.get("split") == "dev"),  # zangia test-ийг харахгүй
]:
    if Path(path).exists():
        rows = [json.loads(l) for l in open(path, encoding="utf-8")]
        lines += [r["text"] for r in rows if keep(r)]
Path("data/tokenizer_corpus.txt").write_text("\n".join(lines), encoding="utf-8")
print("Tokenizer corpus:", len(lines), "мөр")

spm.SentencePieceTrainer.train(
    input="data/tokenizer_corpus.txt",
    model_prefix="tokenizers/cv_bpe",
    model_type="bpe",
    vocab_size=4000,
    character_coverage=0.9995,
    byte_fallback=True,  # танихгүй тэмдэгтийг <unk> болгохгүй, byte болгож хадгална
    unk_id=0, bos_id=1, eos_id=2, pad_id=3,
    user_defined_symbols=["<mask>"],  # pretrain.py-д нуусан token-ийг тэмдэглэнэ
    hard_vocab_limit=False,
)

sp = spm.SentencePieceProcessor(model_file="tokenizers/cv_bpe.model")
print("Vocabulary:", sp.get_piece_size())
for t in ["Python ашиглан 5 жил ажилласан.", "Kubernetes, Terraform", "Node.js-ийг мэддэг байх"]:
    print(t, "->", sp.encode(t, out_type=str))
