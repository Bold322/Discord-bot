"""Төслийн бүтэн RAG урсгалыг локалаар турших: POST /ask → RagService → локал BGE-M3 → pgvector → prompt → generator.

FastAPI app (`create_app`), `RagService`, `retrieve.search`, `build_user_message`, `SYSTEM_PROMPT` нь төслийн код.
Database зөвхөн localhost (анхдагч: 127.0.0.1:5433/bge_m3_local_test, schema bge_m3_test).
`load_settings()`-ийг дуудахгүй, тиймээс rag-worker/.env (production тохиргоо, түлхүүр) ачаалагдахгүй.

--generator capture (анхдагч): OpenAI дуудахгүй, model-д очих prompt-ийг барьж харуулна.
--generator openai: төслийн `Generator`-ийг OPENAI_API_KEY орчны хувьсагчаар ажиллуулна. Түлхүүрийг хэвлэхгүй, хадгалахгүй.
--preflight: API дуудахгүй. OpenAI руу яг юу илгээгдэхийг (model, messages, тохиргоо) --preview-out файлд бичнэ.

Хамгаалалт: DB-д --allow-doc-sha-аас өөр баримт байвал generator дуудахаас өмнө зогсоно
(анхдагч: нийтийн BGE-M3 PDF-ийн sha256), тиймээс зөвхөн тэр PDF-ийн chunk гадагш гарна.

Ажиллуулалт бүр eval-runs/runs.jsonl-д автоматаар нэмэгдэж, eval-runs/report.html шинэчлэгдэнэ (--no-record-оор унтраана).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from time import perf_counter
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_store  # noqa: E402
from bge_m3_local import LocalBgeM3Embedder  # noqa: E402

import psycopg  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from rag_worker import retrieve  # noqa: E402
from rag_worker.api import create_app  # noqa: E402
from rag_worker.prompt import SYSTEM_PROMPT  # noqa: E402
from rag_worker.rag import RagService  # noqa: E402
from rag_worker.retrieve import RetrievedChunk  # noqa: E402

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
DEFAULT_DB = f"postgresql://{__import__('getpass').getuser()}@127.0.0.1:5433/bge_m3_local_test"
EMBEDDING_SOURCE = "huggingface.co/BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181 onnx/ (FP32, CLS, L2)"
# ~/Downloads/BGE-M3-Embedding.pdf (BAAI-ийн нийтийн M3-Embedding нийтлэл) — тест DB-д байгаа цорын ганц баримт.
PUBLIC_PDF_SHA256 = "eb38e53565da260dc1f3d49708f45441936447a7f3c7d7ef025ff62ea3e1e575"
# Төслийн Generator-ийн анхдагч client (generate.py): OpenAI(api_key, timeout=60, max_retries=2).
# temperature, max_tokens, seed тохируулдаггүй тул API-ийн анхдагч утга хэрэглэгдэнэ.
OPENAI_SETTINGS = {"timeout_s": 60, "max_retries": 2, "temperature": None, "max_tokens": None, "seed": None,
                   "note": "temperature/max_tokens/seed: тохируулаагүй (API анхдагч); хариулт давталт бүрт өөр байж болно"}
QUESTIONS = [
    "What is self-knowledge distillation in M3-Embedding?",
    "What are the three retrieval functionalities of M3-Embedding?",
    "BGE-M3 хэдэн хэлийг дэмждэг вэ?",
    "M3-Embedding хамгийн ихдээ хэдэн токен урттай текст боловсруулж чадах вэ?",
    "MCLS гэж юу вэ, урт баримтад яаж тусалдаг вэ?",
    "bge-m3 hed heliig demjdeg ve",
    "Маргааш бороо орох уу?",
]


class CapturingGenerator:
    """OpenAI-ийн оронд: model-д очих байсан мессежийг хадгалаад тэмдэглэгээ буцаана."""

    model = "capture (OpenAI дуудаагүй)"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def generate(self, system_prompt: str, user_message: str) -> str:
        self.calls.append((system_prompt, user_message))
        return "[dry-run] OpenAI дуудаагүй. Prompt бэлэн."


class MeasuringGenerator:
    """Жинхэнэ generator-ийг ороож, prompt-ийн хэмжээ ба хариулт үүсгэх хугацааг тэмдэглэнэ."""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.model = getattr(inner, "model", "?")
        self.last: dict | None = None

    def generate(self, system_prompt: str, user_message: str) -> str:
        import hashlib
        started = perf_counter()
        self.last = {"system": len(system_prompt), "user": len(user_message),
                     # Өөр загвартай харьцуулахад яг ижил prompt өгснийг батлах hash
                     "system_sha256": hashlib.sha256(system_prompt.encode()).hexdigest(),
                     "user_sha256": hashlib.sha256(user_message.encode()).hexdigest(),
                     "messages": [{"role": "system", "content": system_prompt},
                                  {"role": "user", "content": user_message}]}
        try:
            return self.inner.generate(system_prompt, user_message)
        finally:
            self.last["generate_s"] = round(perf_counter() - started, 3)


class RecordingClient:
    """OpenAI client-ийг ороож, хариултын metadata-г (model, usage, finish_reason, id) тэмдэглэнэ.
    Төслийн Generator-т `client=`-ээр өгнө; хүсэлтийн агуулга, параметрийг өөрчлөхгүй."""

    def __init__(self, inner) -> None:
        from types import SimpleNamespace
        self._inner = inner
        self.last: dict | None = None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.last = {"request_params": sorted(k for k in kwargs if k != "messages")}
        response = self._inner.chat.completions.create(**kwargs)
        usage = getattr(response, "usage", None)
        self.last.update({
            "response_model": getattr(response, "model", None), "response_id": getattr(response, "id", None),
            "system_fingerprint": getattr(response, "system_fingerprint", None),
            "finish_reason": response.choices[0].finish_reason if response.choices else None,
            "usage": usage.model_dump(exclude_none=True) if usage is not None else None,
        })
        return response


def check_corpus(db_url: str, schema: str, allowed: set[str]) -> dict:
    """DB-д зөвхөн зөвшөөрөгдсөн баримт байгааг шалгаж, corpus fingerprint буцаана. Зөрвөл SystemExit."""
    import hashlib
    with psycopg.connect(db_url, options=f"-c search_path={schema},public") as conn:
        docs = conn.execute("SELECT id, file_name, content_sha256 FROM documents ORDER BY id").fetchall()
        rows = conn.execute("SELECT chunk_index, content FROM chunks ORDER BY document_id, chunk_index").fetchall()
        foreign = conn.execute("SELECT count(*) FROM chunks c LEFT JOIN documents d ON d.id = c.document_id "
                               "WHERE d.content_sha256 IS NULL OR NOT (d.content_sha256 = ANY(%s))",
                               (sorted(allowed),)).fetchone()[0]
    extra = [f"{name} ({sha[:12]}…)" for _, name, sha in docs if sha not in allowed]
    if extra or foreign or not docs:
        raise SystemExit(f"Corpus шалгалт амжилтгүй: зөвшөөрөөгүй баримт {extra or '-'}, "
                         f"зөвшөөрөөгүй chunk {foreign}, нийт баримт {len(docs)}. Generator дуудсангүй.")
    return {"documents": [{"file_name": name, "content_sha256": sha} for _, name, sha in docs],
            "chunk_count": len(rows),
            "chunks_sha256": hashlib.sha256("\x1e".join(f"{i}\x1f{c}" for i, c in rows).encode()).hexdigest(),
            "allowed_doc_sha256": sorted(allowed)}


def write_preview(args, run: dict, previews: list[dict], questions: list[str]) -> None:
    """OpenAI руу илгээгдэх payload-ийг (API дуудалгүйгээр) файлд бичиж, хураангуйг хэвлэнэ."""
    import json
    not_called = [q["question"] for q in run["questions"] if q["status"] != "dry_run"]
    total_chars = sum(len(m["content"]) for p in previews for m in p["request"]["messages"])
    preview = {
        "created_at": eval_store.now_iso(), "purpose": "OpenAI руу илгээгдэх payload-ийн урьдчилсан харагдац (API дуудаагүй)",
        "endpoint": "https://api.openai.com/v1/chat/completions (OPENAI_BASE_URL тохируулаагүй үед)",
        "model": args.openai_model, "request_body_fields": ["model", "messages"],
        "client_settings": OPENAI_SETTINGS, "sdk": _sdk_version(),
        "corpus": run["corpus"], "retrieval": run["retrieval"], "embedding": run["embedding"],
        "requests": previews, "questions_without_request": not_called,
        "totals": {"requests": len(previews), "message_chars": total_chars},
        "not_sent": ["DB-ийн бусад chunk", "эх PDF файл", "embedding вектор", ".env болон бусад тохиргоо",
                     "асуулт/хариултын түүх (runs.jsonl)"],
    }
    args.preview_out.parent.mkdir(parents=True, exist_ok=True)
    args.preview_out.write_text(json.dumps(preview, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\npreflight: {len(previews)} хүсэлт илгээгдэх байсан, {len(not_called)} асуулт model дуудахгүй "
          f"({'; '.join(not_called) or '-'}). Нийт мессеж {total_chars} тэмдэгт.\npayload: {args.preview_out}")


def _sdk_version() -> str:
    from importlib.metadata import version
    return f"openai-python {version('openai')}"


def db_label(url: str) -> str:
    parsed = urlparse(url)  # хэрэглэгч, нууц үгийг хадгалахгүй
    return f"{parsed.hostname}:{parsed.port or 5432}/{parsed.path.lstrip('/')}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    parser.add_argument("questions", nargs="*")
    parser.add_argument("--db-url", default=DEFAULT_DB)
    parser.add_argument("--schema", default="bge_m3_test")
    parser.add_argument("--threshold", type=float, default=0.50)  # config.py-ийн SIMILARITY_THRESHOLD анхдагч
    parser.add_argument("--top-k", type=int, default=5)  # config.py-ийн TOP_K анхдагч
    parser.add_argument("--generator", choices=["capture", "openai"], default="capture")
    parser.add_argument("--openai-model", default="gpt-4.1")  # config.py-ийн OPENAI_MODEL анхдагч
    parser.add_argument("--show-prompt", action="store_true", help="Эхний олдсон асуултын бүтэн prompt-ийг хэвлэнэ")
    parser.add_argument("--label", default="", help="Ажиллуулалтын тэмдэглэл, жишээ нь 'gpt-4.1 baseline'")
    parser.add_argument("--runs-dir", type=Path, default=eval_store.RUNS_DIR)
    parser.add_argument("--no-record", action="store_true", help="Үр дүнг хадгалахгүй")
    parser.add_argument("--allow-doc-sha", action="append", default=None,
                        help="DB-д байж болох баримтын sha256 (анхдагч: нийтийн BGE-M3 PDF)")
    parser.add_argument("--preflight", action="store_true",
                        help="API дуудахгүй: OpenAI руу илгээгдэх payload-ийг --preview-out файлд бичнэ")
    parser.add_argument("--preview-out", type=Path, default=eval_store.RUNS_DIR / "openai-payload-preview.json")
    args = parser.parse_args()

    if urlparse(args.db_url).hostname not in LOCAL_HOSTS:
        raise SystemExit("Зөвхөн localhost database зөвшөөрнө")
    if not args.schema.isidentifier():
        raise SystemExit("schema нэр буруу")
    if args.preflight:
        if args.generator != "capture":
            raise SystemExit("--preflight нь API дууддаггүй: --generator openai-тай хамт өгөхгүй")
        args.no_record = True
    allowed = set(args.allow_doc_sha or [PUBLIC_PDF_SHA256])

    recorder = None
    if args.generator == "openai":
        from openai import OpenAI
        from rag_worker.generate import Generator

        key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not key:
            raise SystemExit("OPENAI_API_KEY орчны хувьсагч хоосон байна")
        # Төслийн Generator-ийн анхдагчтай ижил client; зөвхөн хариултын metadata-г тэмдэглэх давхарга нэмнэ.
        recorder = RecordingClient(OpenAI(api_key=key, timeout=OPENAI_SETTINGS["timeout_s"],
                                          max_retries=OPENAI_SETTINGS["max_retries"]))
        inner = Generator(key, model=args.openai_model, client=recorder)
        del key
    else:
        inner = CapturingGenerator()
    generator = MeasuringGenerator(inner)
    questions = args.questions or QUESTIONS

    run = {
        "run_id": eval_store.new_run_id(),
        "started_at": eval_store.now_iso(),
        "status": "running",
        "label": args.label,
        "git": eval_store.git_info(Path(__file__).resolve().parents[2]),
        "generator": {"kind": args.generator, "model": args.openai_model if args.generator == "openai" else None,
                      # Зөвхөн host (түлхүүр, path биш): OpenAI эсвэл OPENAI_BASE_URL-ээр заасан өөр endpoint эсэхийг ялгана.
                      "endpoint": (urlparse(os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").netloc
                                   if args.generator == "openai" else None),
                      "settings": OPENAI_SETTINGS if args.generator == "openai" else None,
                      "sdk": _sdk_version() if args.generator == "openai" else None},
        "prompt": {"system_sha256": None, "builder": "rag_worker.prompt.build_user_message + SYSTEM_PROMPT"},
        "embedding": {"model": "BAAI/bge-m3", "source": EMBEDDING_SOURCE},
        "retrieval": {"threshold": args.threshold, "top_k": args.top_k, "db": db_label(args.db_url),
                      "schema": args.schema, "chunk_count": None},
        "questions_planned": len(questions),
        "questions": [],
        "error": None,
    }
    corpus = check_corpus(args.db_url, args.schema, allowed)  # зөрвөл энд зогсоно: generator дуудагдахгүй
    run["corpus"] = corpus
    print(f"corpus OK: {', '.join(d['file_name'] for d in corpus['documents'])} · {corpus['chunk_count']} chunk · "
          f"fingerprint {corpus['chunks_sha256'][:16]}…")
    previews = []
    started_run = perf_counter()
    try:
        embedder = LocalBgeM3Embedder(args.model_dir)

        def search(embedding: list[float]) -> list[RetrievedChunk]:
            with psycopg.connect(args.db_url, options=f"-c search_path={args.schema},public") as conn:
                return retrieve.search(conn, embedding, threshold=args.threshold, top_k=args.top_k)

        client = TestClient(create_app(RagService(embedder=embedder, generator=generator, search=search)))
        chunk_text = {}
        with psycopg.connect(args.db_url, options=f"-c search_path={args.schema},public") as conn:
            for index, content in conn.execute("SELECT chunk_index, content FROM chunks").fetchall():
                chunk_text[index] = " ".join(content.split())
        run["retrieval"]["chunk_count"] = corpus["chunk_count"]
        run["retrieval"]["chunks_sha256"] = corpus["chunks_sha256"]  # өмнөх run-уудтай ижил тооцоолол
        run["load_before"] = eval_store.system_load()

        print(f"run={run['run_id']} generator={generator.model} threshold={args.threshold} top_k={args.top_k} "
              f"db={db_label(args.db_url)} schema={args.schema}")
        shown = False
        for number, question in enumerate(questions, start=1):
            generator.last = None
            if recorder:
                recorder.last = None
            started = perf_counter()
            response = client.post("/ask", json={"question": question})
            elapsed = perf_counter() - started
            record = {"index": number, "question": question, "http_status": response.status_code,
                      "elapsed_s": round(elapsed, 3), "found": None, "answer": None, "error": None,
                      "sources": [], "prompt_chars": None, "generate_s": None, "prompt_sha256": None,
                      "response_meta": None}
            if generator.last:
                record["prompt_sha256"] = {"system": generator.last["system_sha256"],
                                           "user": generator.last["user_sha256"]}
                run["prompt"]["system_sha256"] = generator.last["system_sha256"]
            if recorder and recorder.last:
                record["response_meta"] = recorder.last
            print(f"\n=== {question}\nHTTP {response.status_code} · {elapsed:.2f}s")
            if response.status_code != 200:
                record["status"] = "error"
                record["error"] = response.text[:1000]
                print(eval_store.redact(response.text[:500], strict=True))
                run["questions"].append(record)
                continue
            body = response.json()
            record["found"] = body["found"]
            record["sources"] = [
                {"chunk_index": s["chunk_index"], "similarity": s["similarity"], "title": s["title"],
                 "file_name": s["file_name"], "preview": chunk_text.get(s["chunk_index"], "")[:240]}
                for s in body["sources"]
            ]
            if generator.last:
                record["prompt_chars"] = {"system": generator.last["system"], "user": generator.last["user"]}
                if args.generator != "capture":  # capture нь хариулт үүсгэдэггүй: хугацаа нь утгагүй
                    record["generate_s"] = generator.last.get("generate_s")
                previews.append({"index": number, "question": question,
                                 "sources": [(s["chunk_index"], s["similarity"]) for s in body["sources"]],
                                 "request": {"model": args.openai_model, "messages": generator.last["messages"]},
                                 "prompt_sha256": record["prompt_sha256"]})
            if not body["found"]:
                record["status"] = "not_found"
                record["answer"] = body["answer"]
            elif args.generator == "capture":
                record["status"] = "dry_run"  # хариулт үүсгээгүй: placeholder-ийг хариулт гэж хадгалахгүй
            else:
                record["status"] = "answered"
                record["answer"] = body["answer"]
            run["questions"].append(record)

            print(f"found={body['found']} sources={len(body['sources'])}")
            for s in body["sources"]:
                print(f"  #{s['chunk_index']:>2} sim={s['similarity']:.4f} {s['file_name']}  "
                      f"{chunk_text.get(s['chunk_index'], '')[:110]}…")
            print("answer:", body["answer"])
            if record["prompt_chars"]:
                print(f"prompt: system {record['prompt_chars']['system']} chars + "
                      f"user {record['prompt_chars']['user']} chars ({len(body['sources'])} excerpt)")
            if args.show_prompt and not shown and isinstance(inner, CapturingGenerator) and inner.calls:
                system_prompt, user_message = inner.calls[-1]
                assert system_prompt == SYSTEM_PROMPT
                print("--- user message ---\n" + user_message + "\n--- end ---")
                shown = True
        errors = sum(q["status"] == "error" for q in run["questions"])
        run["status"] = "completed" if errors == 0 else ("failed" if errors == len(questions) else "partial")
        if args.preflight:
            write_preview(args, run, previews, questions)
    except KeyboardInterrupt:
        run["status"] = "interrupted"
        raise
    except Exception as exc:
        run["status"] = "failed"
        run["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        run["load_after"] = eval_store.system_load()
        run["finished_at"] = eval_store.now_iso()
        run["duration_s"] = round(perf_counter() - started_run, 3)
        if not args.no_record:
            runs_file = args.runs_dir / "runs.jsonl"
            eval_store.append_run(run, runs_file)
            report = eval_store.render(runs_file, args.runs_dir / "report.html",
                                       repo=Path(__file__).resolve().parents[2])
            print(f"\nхадгаллаа: {runs_file} ({run['status']}, {len(run['questions'])}/{len(questions)} асуулт)"
                  f"\nтайлан: {report}")


if __name__ == "__main__":
    main()
