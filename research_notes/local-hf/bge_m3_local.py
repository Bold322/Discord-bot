"""BAAI/bge-m3-ийн албан ёсны FP32 ONNX жинг DeepInfra-гүйгээр Mac дээр ажиллуулах туршилт.

`LocalBgeM3Embedder` нь `rag_worker.embedder.Embedder`-тэй ижил интерфэйстэй (`model`, `dim`, `embed`),
тиймээс `RagService`, `ingest_bytes` зэрэгт шууд орно. Сүлжээ, database, bucket, OpenAI дуудахгүй.

Жин: https://huggingface.co/BAAI/bge-m3/tree/5617a9f61b028005a4858fdac845db406aefb181/onnx
Хэрэглээ:
    PYTHONPATH=rag-worker/src:<onnxruntime, tokenizers, numpy-тэй site-packages> \
        rag-worker/.venv/bin/python research_notes/local-hf/bge_m3_local.py <onnx хавтас>
"""
from __future__ import annotations

import argparse
import resource
import sys
from collections.abc import Sequence
from pathlib import Path
from time import perf_counter

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer


class LocalBgeM3Embedder:
    """Dense вектор: эхний (CLS) токены сүүлийн давхаргын гаралт, нэгж урттай болгосон."""

    def __init__(self, model_dir: Path, *, model: str = "BAAI/bge-m3", dim: int = 1024,
                 batch_size: int = 8, max_length: int = 8192, threads: int = 4) -> None:
        self.model = model
        self.dim = dim
        self.batch_size = batch_size
        self.tokens_used = 0
        self._tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self._tok.enable_truncation(max_length)
        self._tok.enable_padding(pad_id=1, pad_token="<pad>")  # XLM-RoBERTa-ийн <pad> = 1
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        self._session = ort.InferenceSession(str(model_dir / "model.onnx"), opts,
                                             providers=["CPUExecutionProvider"])
        self._inputs = [i.name for i in self._session.get_inputs()]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            vectors.extend(self._embed_batch(list(texts[start:start + self.batch_size])))
        return vectors

    def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        encodings = self._tok.encode_batch(batch)
        feed = {
            "input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in encodings], dtype=np.int64),
        }
        self.tokens_used += int(feed["attention_mask"].sum())
        outputs = self._session.run(None, {name: feed[name] for name in self._inputs})
        hidden = outputs[0]
        cls = hidden[:, 0] if hidden.ndim == 3 else hidden
        cls = cls / np.linalg.norm(cls, axis=1, keepdims=True)
        if cls.shape[1] != self.dim:
            raise RuntimeError(f"{cls.shape[1]} хэмжээст вектор гарлаа, хүлээсэн нь {self.dim}")
        return cls.astype(np.float32).tolist()


DOCUMENT = """# Дотоод журам (зохиомол жишээ)

Ажилтан ээлжийн амралтаа хоёр долоо хоногийн өмнө хүний нөөцөд мэдэгдэнэ. Амралтын хүсэлтийг
шууд удирдлага баталсны дараа системд бүртгэнэ.

Ажлын зөөврийн компьютер эвдэрвэл дотоод сүлжээний тусламжийн төвд тасалбар нээнэ. Тасалбарт
төхөөрөмжийн серийн дугаар, алдааны зургийг хавсаргана.

Travel expenses are reimbursed within five working days of submitting receipts. Receipts must be
uploaded as PDF files to the finance folder.

Мэдлэгийн санд PDF, DOCX, Markdown болон энгийн текст файл оруулж болно. Нэг агуулгатай файлыг
давтаж оруулахад дахин боловсруулалт хийхгүй.
""" * 3


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from benchmark import ABSENT, CASES  # нийлэг баримт, асуултууд (өмнөх INT8 туршилттай ижил)

    start = perf_counter()
    embedder = LocalBgeM3Embedder(args.model_dir)
    print(f"load_s {perf_counter() - start:.2f}")
    print("onnx_inputs", embedder._inputs, "outputs",
          [(o.name, o.shape) for o in embedder._session.get_outputs()])

    # 1. Хэмжээс, нэгж урт, batch-ийн padding үр дүнд нөлөөлөхгүй эсэх
    texts = [CASES[0][0], CASES[6][0], "Сайн уу"]
    batched = np.array(embedder.embed(texts))
    single = np.array([embedder.embed([t])[0] for t in texts])
    print("dim", batched.shape[1], "norms", np.round(np.linalg.norm(batched, axis=1), 6).tolist(),
          "batch_vs_single_max_abs_diff", float(np.abs(batched - single).max()))

    # 2. Зөв баримт олох сорил (benchmark.py-тай ижил хэмжүүр)
    docs = np.array(embedder.embed([c[0] for c in CASES]))
    times = []
    for label, indices, col in [("mn→mn", range(6), 1), ("mn→en", range(6, 12), 1), ("latin→both", range(12), 2)]:
        ranks, hits = [], []
        for i in indices:
            t = perf_counter()
            q = np.array(embedder.embed([CASES[i][col]])[0])
            times.append((perf_counter() - t) * 1000)
            scores = docs @ q
            rank = list(np.argsort(-scores)).index(i) + 1
            ranks.append(rank)
            hits.append(rank <= 5 and scores[i] >= .5)
        print(label, "n", len(ranks), "top1", ranks.count(1), "top5", sum(r <= 5 for r in ranks),
              "top5@0.50", sum(hits), "ranks", ranks)
    absent = [round(float(max(docs @ np.array(embedder.embed([q])[0]))), 6) for q in ABSENT]
    print("query_median_ms", round(float(np.median(times)), 2), "absent_max", absent)

    # 3. Төслийн урсгал: chunk_text → embed → RagService.ask (санах ой дахь хайлт, хуурамч generator)
    from rag_worker.chunker import chunk_text
    from rag_worker.rag import RagService
    from rag_worker.retrieve import RetrievedChunk

    chunks = [c.text for c in chunk_text(DOCUMENT)]
    t = perf_counter()
    matrix = np.array(embedder.embed(chunks))
    elapsed = perf_counter() - t
    print("chunks", len(chunks), "chunk_chars", [len(c) for c in chunks],
          f"embed_s {elapsed:.2f}", "tokens", embedder.tokens_used)

    def search(embedding: list[float]) -> list[RetrievedChunk]:
        scores = matrix @ np.array(embedding)
        order = [i for i in np.argsort(-scores) if scores[i] >= 0.50][:5]
        return [RetrievedChunk("Дотоод журам", "policy.md", int(i), chunks[i], float(scores[i])) for i in order]

    class EchoGenerator:
        def generate(self, system_prompt: str, user_message: str) -> str:
            return "(generator дуудагдсан)"

    service = RagService(embedder=embedder, generator=EchoGenerator(), search=search)
    for question in ["Лаптоп асахгүй бол хаана хандах вэ?", "Цалин хэдний өдөр буудаг вэ?"]:
        answer = service.ask(question)
        top = [(c.chunk_index, round(c.similarity, 4)) for c in answer.chunks]
        print("ask", question, "found", answer.found, "chunks(index, sim)", top)

    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**30  # macOS: байт
    print(f"peak_rss_gib {rss:.2f}")


if __name__ == "__main__":
    main()
