# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2,<3", "onnxruntime>=1.20,<2", "tokenizers==0.22.2"]
# ///
"""Offline inference benchmark. Downloads only selected public model files, never uploads data."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
from time import perf_counter

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

FILES = {
    "bge": ("Xenova/bge-m3", "4de13258303883538bd53b696b452bf8099f0858", {
        "bge.json": ("tokenizer.json", "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790"),
        "bge.onnx": ("onnx/model_int8.onnx", "a206e10e995aa2a833924bcd725ba5dd6c3425cd34bac3cf2b5677cd2a1c51d6"),
    }),
    "e5": ("Xenova/multilingual-e5-small", "761b726dd34fb83930e26aab4e9ac3899aa1fa78", {
        "e5.json": ("tokenizer.json", "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
        "e5.onnx": ("onnx/model_int8.onnx", "4d24e2bc01a447951524466ef533e52944bf48509e6552810bcee1a2711cb02c"),
    }),
    "cv": ("srish327/deberta-v3-skillspan-crf", "d753904f17c729b9acab16284997afb4017ce3f0", {
        "cv.json": ("tokenizer.json", "40b244adff13af033491ed93e56c53ecfc9c652cde898ac62c09eebcad940f34"),
        "cv.onnx": ("onnx/model_quantized.onnx", "09fe03b75587f15a81f49911fd1ab41cef0cc56869e7f4aa8e5df1f9f1db67cd"),
        "crf.json": ("skillex_crf.json", "d2f964f21a0ee6b7f06ab524f2e116b598944495d85a9a5f6d8e8107144a1d13"),
    }),
}


def download(name, folder):
    repo, revision, files = FILES[name]
    for local, (remote, expected) in files.items():
        path = folder / local
        if not path.exists():
            with tempfile.TemporaryDirectory(dir=folder) as staging:
                tmp = Path(staging) / local
                url = f"https://huggingface.co/{repo}/resolve/{revision}/{remote}"
                subprocess.run(["curl", "-fsSL", "--retry", "2", "--max-time", "600", url, "-o", str(tmp)], check=True)
                with tmp.open("rb") as f:
                    if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                        raise ValueError(f"Unexpected download checksum for {local}")
                path.hardlink_to(tmp)
                continue
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError(f"Unexpected checksum for {path}")


# Synthetic documents and queries, not real policies. One correct document per pair.
CASES = [
    ("Ажилтан ээлжийн амралтаа хоёр долоо хоногийн өмнө хүний нөөцөд мэдэгдэнэ.", "Амрах хүсэлтээ хэзээ өгөх вэ?", "amrah huseltee hezee uguh ve"),
    ("Өвчний чөлөө авсан хүн эмнэлгийн магадлагаа бүрдүүлнэ.", "Өвдвөл ямар бичиг авчрах вэ?", "uvdvul yamar bichig avchrah ve"),
    ("Ажлын зөөврийн компьютер эвдэрвэл дотоод сүлжээний тусламжийн төвд тасалбар нээнэ.", "Лаптоп асахгүй бол хаана хандах вэ?", "laptop asahgui bol haana handah ve"),
    ("Шинэ ажилтны цахим шуудангийн хаягийг мэдээллийн технологийн алба үүсгэнэ.", "Компанийн имэйлийг хэн нээх вэ?", "kompaniin emailiig hen neeh ve"),
    ("Дуут зурвасыг эхлээд бичвэр болгож, дараа нь асуултыг туслахад дамжуулна.", "Яриаг яаж текст рүү хөрвүүлдэг вэ?", "yariag yaaj text ruu hurvuuldeg ve"),
    ("Нэг агуулгатай файлыг давтаж оруулахад дахин боловсруулалт хийхгүй.", "Ижил баримт хоёр удаа нэмбэл яах вэ?", "ijil barimt hoyor udaa nembel yah ve"),
    ("Travel expenses are reimbursed within five working days of submitting receipts.", "Томилолтын мөнгө хэд хоногт буцааж олгох вэ?", "tomiloltiin mungu hed honogt butsaaj olgoh ve"),
    ("Reset your forgotten password using the recovery link on the sign-in screen.", "Нууц үгээ мартсан бол яаж сэргээх вэ?", "nuuts ugee martsan bol yaj sergeeh ve"),
    ("Documents uploaded to the knowledge base must be PDF, DOCX, Markdown or plain text.", "Мэдлэгийн санд ямар өргөтгөлтэй файл орох вэ?", "medlegiin sand yamar urgutgultei file oroh ve"),
    ("The backend developer vacancy requires three years of Python experience.", "Сервер хөгжүүлэгчид хэдэн жилийн туршлага хэрэгтэй вэ?", "server hugjuulegchid heden jiliin turshlaga heregtei ve"),
    ("The design team is hiring a junior illustrator familiar with vector graphics.", "Зураачийн ажлын байр ямар түвшнийх вэ?", "zuraachiin ajliin bair yamar tuvshniih ve"),
    ("Only administrators may edit the shared spreadsheet in Google Drive.", "Хамтын хүснэгтийг засах эрх хэнд бий вэ?", "hamtiin husnegtiig zasah erh hend bii ve"),
]
ABSENT = ["Маргааш бороо орох уу?", "Оффисын зогсоолын төлбөр хэд вэ?", "Гэрээс ажиллахыг зөвшөөрдөг үү?", "Цалин хэдний өдөр буудаг вэ?"]


def retrieve(name, tok, session):
    def embed(text, query=False):
        if name == "e5":
            text = ("query: " if query else "passage: ") + text
        enc = tok.encode(text)
        inputs = {"input_ids": [enc.ids], "attention_mask": [enc.attention_mask], "token_type_ids": [enc.type_ids]}
        hidden = session.run(None, {i.name: np.array(inputs[i.name], dtype=np.int64) for i in session.get_inputs()})[0][0]
        vec = hidden[0] if name == "bge" else hidden.mean(axis=0)  # single input, no padding
        return vec / np.linalg.norm(vec)

    docs = np.stack([embed(x[0]) for x in CASES])
    times = []
    for label, indices, col in [("mn→mn", range(6), 1), ("mn→en", range(6, 12), 1), ("latin→both", range(12), 2)]:
        ranks, hits = [], []
        for i in indices:
            start = perf_counter()
            vec = embed(CASES[i][col], True)
            times.append((perf_counter() - start) * 1000)
            scores = docs @ vec
            rank = list(np.argsort(-scores)).index(i) + 1
            ranks.append(rank)
            hits.append(rank <= 5 and scores[i] >= .5)
        print(label, "n", len(ranks), "top1", ranks.count(1), "top5", sum(r <= 5 for r in ranks),
              "top5@0.50", sum(hits), "ranks", ranks)
    print("dim", docs.shape[1], "median_ms", round(np.median(times), 2),
          "absent_max", [round(float(max(docs @ embed(q, True))), 6) for q in ABSENT])


def run(name, folder):
    print(name, flush=True)
    download(name, folder)
    tok = Tokenizer.from_file(str(folder / f"{name}.json"))
    tok.no_truncation()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    session = ort.InferenceSession(str(folder / f"{name}.onnx"), opts, providers=["CPUExecutionProvider"])
    if name == "cv":
        evaluate_cv(tok, session, json.loads((folder / "crf.json").read_text())[1])
    else:
        retrieve(name, tok, session)


def knowledge_spans(text, tok, session, crf):
    # Sentence-level BIO decoding on first subwords, second head = KNOWLEDGE.
    words = list(re.finditer(r"[\w]+(?:['’.\-][\w]+)*|[^\s]", text))
    if not words:
        return set()
    enc = tok.encode([w.group() for w in words], is_pretokenized=True)
    ids = enc.word_ids
    starts = [i for i, w in enumerate(ids) if w is not None and w != ids[i - 1]]
    assert len(starts) == len(words) and len(ids) <= 512
    logits = session.run(None, {"input_ids": np.array([enc.ids], dtype=np.int64),
                                "attention_mask": np.array([enc.attention_mask], dtype=np.int64)})[0]
    emit = logits[0, starts, 3:]
    scores = np.array(crf["start"]) + emit[0]
    back = []
    for row in emit[1:]:
        pair = scores[:, None] + crf["transitions"]
        back.append(pair.argmax(axis=0))
        scores = pair.max(axis=0) + row
    path = [scores.argmax()]
    for step in reversed(back):
        path.append(step[path[-1]])
    spans, begin = set(), None
    for i, tag in enumerate(path[::-1] + [0]):
        if tag != 2 and begin is not None:
            spans.add((begin, words[i-1].end()))
            begin = None
        if tag == 1:
            begin = words[i].start()
    return spans


def evaluate_cv(tok, session, crf):
    root = Path(__file__).resolve().parents[2] / "cv-matcher/data/real"
    for source in ("zangia", "skillspan"):
        rows = (json.loads(line) for line in (root / f"{source}_labeled.jsonl").read_text().splitlines())
        n = tp = pred_count = gold_count = 0
        start = perf_counter()
        for row in rows:
            if row["split"] != "test":
                continue
            gold = set(map(tuple, row["spans"]))
            pred = knowledge_spans(row["text"], tok, session, crf)
            n += 1
            tp += len(gold & pred)
            pred_count += len(pred)
            gold_count += len(gold)
        print(source, "n", n, "tp/pred/gold", tp, pred_count, gold_count,
              f"P={tp/max(1,pred_count):.4f} R={tp/gold_count:.4f} F1={2*tp/(gold_count+pred_count):.4f}",
              f"{perf_counter()-start:.2f}s", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="+", choices=list(FILES))
    parser.add_argument("--cache", type=Path, help="Keep downloaded weights in this folder. Default: temporary.")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        directory = args.cache or Path(temp)
        directory.mkdir(parents=True, exist_ok=True)
        for model in args.models:
            run(model, directory)
