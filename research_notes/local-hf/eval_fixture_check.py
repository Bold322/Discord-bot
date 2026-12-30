"""eval_store.py болон eval_viewer.html-ийг FIXTURE өгөгдлөөр шалгана. Жинхэнэ eval-runs/runs.jsonl-д хүрэхгүй.

    python research_notes/local-hf/eval_fixture_check.py <түр хавтас> [<bge-m3 onnx хавтас>]

Хоёр дахь аргумент өгвөл ask_local.py --generator openai-г localhost дээрх хуурамч OpenAI-нийцтэй сервертэй
ажиллуулж (гадаад API дуудахгүй), хариулт автоматаар хадгалагдаж тайланд орохыг шалгана.

Fixture-ийн бүх ажиллуулалт label-даа "FIXTURE" гэж тэмдэглэгдсэн, хариултууд нь зохиомол туршилтын текст.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_store  # noqa: E402

SRC = [{"chunk_index": 38, "similarity": 0.6134, "title": "BGE-M3-Embedding", "file_name": "BGE-M3-Embedding.pdf",
        "preview": "FIXTURE preview"},
       {"chunk_index": 19, "similarity": 0.6075, "title": "BGE-M3-Embedding", "file_name": "BGE-M3-Embedding.pdf",
        "preview": "FIXTURE preview"}]


def q(index, question, status, answer=None, sources=SRC, error=None, http=200, gen=0.9):
    return {"index": index, "question": question, "status": status, "http_status": http, "elapsed_s": 1.0 + index / 10,
            "found": status not in ("not_found", "error"), "answer": answer, "error": error,
            "sources": sources if status != "not_found" else [], "prompt_chars": {"system": 1436, "user": 2400},
            "generate_s": gen if status == "answered" else None}


def run(run_id, started, kind, model, questions, status="completed", error=None):
    return {"run_id": run_id, "started_at": started, "finished_at": started, "duration_s": 5.0, "status": status,
            "label": f"FIXTURE {model or kind}", "git": {"branch": "fixture", "commit": "0000000", "dirty": True},
            "generator": {"kind": kind, "model": model}, "embedding": {"model": "BAAI/bge-m3", "source": "FIXTURE"},
            "retrieval": {"threshold": 0.5, "top_k": 5, "db": "127.0.0.1:5433/fixture", "schema": "fixture",
                          "chunk_count": 71},
            "questions_planned": len(questions), "questions": questions, "error": error}


def main() -> None:
    folder = Path(sys.argv[1])
    runs_file, out = folder / "runs.jsonl", folder / "report.html"
    for stale in (runs_file, folder / "benchmarks.jsonl"):
        if stale.exists():
            stale.unlink()
    Q1, Q2, Q3 = "FIXTURE: self-knowledge distillation гэж юу вэ?", "FIXTURE: хэдэн токен?", "FIXTURE: бороо орох уу?"
    eval_store.append_run(run("fx-1", "2026-12-30T10:00:00+08:00", "capture", None,
                              [q(1, Q1, "dry_run"), q(2, Q2, "dry_run"), q(3, Q3, "not_found", "Олдсонгүй.")]), runs_file)
    eval_store.append_run(run("fx-2", "2026-12-30T11:00:00+08:00", "openai", "gpt-4.1",
                              [q(1, Q1, "answered", "FIXTURE хариулт A </script><img src=x onerror=alert(1)>"),
                               q(2, Q2, "answered", "FIXTURE: max token: 8192 хүртэл."),
                               q(3, Q3, "not_found", "Олдсонгүй.")]), runs_file)
    eval_store.append_run(run("fx-3", "2026-12-30T12:00:00+08:00", "openai", "other-model",
                              [q(1, Q1, "answered", "FIXTURE хариулт B", gen=0.4),
                               q(2, Q2, "answered", "FIXTURE B", sources=SRC[:1], gen=0.5)], status="partial"), runs_file)
    eval_store.append_run(run("fx-4", "2026-12-30T13:00:00+08:00", "openai", "gpt-4.1",
                              [q(1, Q1, "error", error="Incorrect API key provided: sk-abc12***********wxyz", http=502)],
                              status="failed", error="password=hunter2 postgresql://u:pw@127.0.0.1:5433/x"), runs_file)
    with runs_file.open("a") as f:  # эвдэрсэн болон өөр schema-тай мөрийг алгасах ёстой
        f.write("{not json\n")
        f.write(json.dumps({"schema": 0, "run_id": "old"}) + "\n")

    eval_store.render(runs_file, out)
    runs, warnings = eval_store.load_runs(runs_file)
    stored = runs_file.read_text()
    html = out.read_text()

    assert [r["run_id"] for r in runs] == ["fx-1", "fx-2", "fx-3", "fx-4"], runs
    assert len(warnings) == 2, warnings
    assert "sk-abc12" not in stored and "hunter2" not in stored and ":pw@" not in stored, "credential далдлагдаагүй"
    assert "max token: 8192" in stored, "хариултын агуулга эвдэрсэн"
    assert html.count("</script>") == 2 and "<\\/script><img" in html, "</script> escape хийгдээгүй"
    assert "/*__EVAL_DATA__*/" not in html
    print(f"OK viewer: {len(runs)} fixture ажиллуулалт, {len(warnings)} анхааруулга, redaction/escape зөв → {out}")

    check_imports(folder / "imports")
    check_benchmark_records(folder)
    if len(sys.argv) > 2:
        check_openai_path(folder / "openai-path", Path(sys.argv[2]))


# benchmark.py-ийн гаралттай ижил хэлбэр, тоонууд нь FIXTURE (дотоод уялдаатай).
FIXTURE_RESULTS = """cv
zangia n 1 tp/pred/gold 0 0 1 P=0 R=0 F1=0 0.1s
bge
mn→mn n 3 top1 2 top5 3 top5@0.50 3 ranks [1, 2, 1]
mn→en n 3 top1 3 top5 3 top5@0.50 2 ranks [1, 1, 1]
latin→both n 4 top1 1 top5 3 top5@0.50 0 ranks [1, 6, 2, 3]
dim 1024 median_ms 9.5 absent_max [0.41, 0.49]
e5
mn→mn n 1 top1 1 top5 1 top5@0.50 1 ranks [1]
"""


def check_imports(folder: Path) -> None:
    import shutil
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    imports_file, repo = folder / "imports.jsonl", Path(__file__).resolve().parents[2]
    good, bad = folder / "results_good.txt", folder / "results_bad.txt"
    good.write_text(FIXTURE_RESULTS)
    # top1=3 гэж бичсэн ч ranks-д 1 нь хоёр л байна: тоог засаж/таамаглахгүй, алдаа гэж тэмдэглэх ёстой.
    bad.write_text(FIXTURE_RESULTS.replace("top1 2 top5 3", "top1 3 top5 3"))

    rec = eval_store.import_benchmark(good, imports_file, repo)
    assert rec["parse_status"] == "ok" and rec["result"]["datasets"][0]["ranks"] == [1, 2, 1], rec
    assert rec["source"]["git_tracked"] is False and rec["source"]["git_commit"] is None
    assert eval_store.import_benchmark(good, imports_file, repo).get("_skipped"), "давхардсан импорт"
    rec_bad = eval_store.import_benchmark(bad, imports_file, repo)
    assert rec_bad["parse_status"] == "error" and rec_bad["result"] is None and "зөрчилтэй" in rec_bad["parse_error"]

    eval_store.render(folder / "runs.jsonl", folder / "report.html")
    payload = _payload(folder / "report.html")
    assert [i["verification"] for i in payload["imports"]] == ["verified", "verified"], payload["imports"]
    good.write_text(FIXTURE_RESULTS + "\n")  # импортын дараа эх файл өөрчлөгдөв
    bad.unlink()  # эх файл устав
    eval_store.render(folder / "runs.jsonl", folder / "report.html")
    payload = _payload(folder / "report.html")
    assert [i["verification"] for i in payload["imports"]] == ["changed", "missing"], payload["imports"]
    assert payload["runs"] == [] and payload["imports"][1]["result"] is None
    print("OK imports: зөв → verified, давхардал алгассан, зөрчилтэй → parse error (тоогүй), "
          "өөрчлөгдсөн → changed, устсан → missing")


def check_benchmark_records(folder: Path) -> None:
    """rerun_benchmark.deltas() болон benchmarks.jsonl → тайлан замыг FIXTURE бичлэгээр шалгана."""
    from rerun_benchmark import deltas

    base = eval_store.parse_benchmark_section(FIXTURE_RESULTS, "bge")
    cur = eval_store.parse_benchmark_section(FIXTURE_RESULTS.replace(
        "top1 2 top5 3 top5@0.50 3 ranks [1, 2, 1]", "top1 3 top5 3 top5@0.50 3 ranks [1, 1, 1]"), "bge")
    d = deltas(base, cur)
    assert d["datasets"][0]["top1"] == 1 and d["datasets"][0]["rank_changes"] == [{"query": 1, "base": 2, "cur": 1}], d
    assert all(not x["rank_changes"] for x in d["datasets"][1:]) and d["absent_max"] == [0.0, 0.0]
    load = {"at": "2026-12-30T12:00:00+08:00", "loadavg": [9.0, 9.5, 10.0], "ncpu": 10,
            "top": [{"name": "Blender", "cpu_pct": 300.0}], "blender_processes": ["Blender"], "memory_free_pct": 30}
    rep = {"repeat": 1, "wall_s": 1.0, "model_load_s": 1.0, "median_ms": 12.3, "raw": "FIXTURE raw",
           "load_before": load, "load_after": load}
    check = [{"item": "Хугацаа хэмжих нөхцөл", "status": "not_comparable", "evidence": "FIXTURE"}]
    record = {"run_id": "fx-bench", "kind": "retrieval_benchmark_rerun", "started_at": "2026-12-30T12:00:00+08:00",
              "finished_at": "2026-12-30T12:01:00+08:00", "duration_s": 60, "status": "completed", "error": None,
              "label": "FIXTURE benchmark", "protocol": {"code": "benchmark.py", "function": "retrieve", "cases": [],
                                                       "absent": [], "repeats": 1, "order": "FIXTURE"},
              "environment": {}, "baseline": {"result": base, "source": "FIXTURE", "git_commit": "0000000",
                                              "model": "FIXTURE", "measured_at": None},
              "models": [{"label": "fx", "source": "FIXTURE", "sha256": {"m": "0" * 64}, "result": cur,
                          "deterministic_across_repeats": True, "repeats": [rep], "median_ms_per_repeat": [12.3],
                          "comparability": check, "delta_vs_baseline": d}],
              "load_before": load, "load_after": load}
    eval_store.append_record(record, folder / "benchmarks.jsonl")
    with (folder / "benchmarks.jsonl").open("a") as f:
        f.write('{"schema": 1, "kind": "other"}\n')  # танигдаагүй төрөл → алгасна
    eval_store.render(folder / "runs.jsonl", folder / "report.html")
    payload = _payload(folder / "report.html")
    assert [b["run_id"] for b in payload["benchmarks"]] == ["fx-bench"]
    assert any("benchmarks.jsonl" in w for w in payload["warnings"])
    print("OK benchmark: deltas зөв (top1 +1, ганц rank өөрчлөлт), бичлэг тайланд орсон, танигдаагүй мөр алгассан")


def _payload(report: Path) -> dict:
    html = report.read_text(encoding="utf-8")
    start = html.index('<script id="eval-data" type="application/json">') + len('<script id="eval-data" type="application/json">')
    return json.loads(html[start:html.index("</script>", start)].replace("<\\/", "</"))


FAKE_ANSWER = "FIXTURE хариулт: локал хуурамч сервер буцаав."


def check_openai_path(folder: Path, model_dir: Path) -> None:
    """ask_local.py --generator openai-г localhost дээрх OpenAI-тэй нийцтэй хуурамч сервертэй ажиллуулна."""
    import shutil
    import subprocess
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    seen = {"requests": 0, "mode": "ok", "bodies": [], "headers": None, "paths": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            seen["requests"] += 1
            seen["paths"].append(self.path)
            seen["bodies"].append(json.loads(raw))
            # Header-ийн нэр, утгыг бүртгэнэ; Authorization-ийн утгыг хадгалахгүй (зөвхөн байгаа эсэх).
            seen["headers"] = {k.lower(): ("<байгаа, утгыг хадгалаагүй>" if k.lower() == "authorization" else v)
                               for k, v in self.headers.items()}
            if seen["mode"] == "ok":
                code, body = 200, {"id": "chatcmpl-fixture", "object": "chat.completion", "created": 0,
                                   "model": "fixture-local-model", "system_fingerprint": "fp_fixture",
                                   "choices": [{"index": 0, "finish_reason": "stop",
                                   "message": {"role": "assistant", "content": FAKE_ANSWER}}],
                                   "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
            else:
                code, body = 401, {"error": {"message": "Incorrect API key provided: sk-fixt************1234.",
                                             "type": "invalid_request_error", "code": "invalid_api_key"}}
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    env = {k: v for k, v in os.environ.items()
           if k not in {"OPENAI_API_KEY", "DATABASE_URL", "DEEPINFRA_API_KEY", "PGPASSWORD"}}
    env.update(OPENAI_BASE_URL=f"http://127.0.0.1:{port}/v1", OPENAI_API_KEY="fixture-not-a-real-key")
    script = Path(__file__).resolve().parent / "ask_local.py"

    def run(questions, label, *extra, generator="openai", expect_ok=True):
        cmd = [sys.executable, str(script), str(model_dir), *questions, "--generator", generator,
               "--openai-model", "fixture-local-model", "--label", label, "--runs-dir", str(folder), *extra]
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=300)
        assert (proc.returncode == 0) == expect_ok, (proc.returncode, proc.stderr[-2000:])
        return proc

    Q_OK = ["What is self-knowledge distillation in M3-Embedding?", "Маргааш бороо орох уу?"]
    try:
        # 1) preflight: API дуудахгүй, payload-ийг файлд бичнэ, run хадгалахгүй
        preview_file = folder / "preview.json"
        run(Q_OK, "FIXTURE preflight", "--preflight", "--preview-out", str(preview_file), generator="capture")
        assert seen["requests"] == 0 and not (folder / "runs.jsonl").exists(), "preflight API дуудсан эсвэл run бичсэн"
        # 2) зөвшөөрөөгүй corpus: generator дуудахаас өмнө зогсох ёстой
        bad = run(Q_OK, "FIXTURE bad corpus", "--allow-doc-sha", "0" * 64, expect_ok=False)
        assert "Corpus шалгалт амжилтгүй" in bad.stderr and seen["requests"] == 0
        assert not (folder / "runs.jsonl").exists(), "corpus алдаатай үед run бичигдсэн"
        # 3) амжилттай хариулт, 4) 401
        run(Q_OK, "FIXTURE openai-path ok")
        seen["mode"] = "401"
        run(Q_OK[:1], "FIXTURE openai-path 401")
    finally:
        server.shutdown()

    preview = json.loads(preview_file.read_text())
    assert preview["totals"]["requests"] == 1 and preview["questions_without_request"] == [Q_OK[1]]
    sent = seen["bodies"][0]
    assert set(sent) == {"model", "messages"}, sorted(sent)  # Generator зөвхөн model, messages илгээнэ
    assert sent == preview["requests"][0]["request"], "preflight payload бодит хүсэлттэй таарахгүй"
    assert seen["paths"][0] == "/v1/chat/completions"
    assert preview["corpus"]["documents"][0]["file_name"] == "BGE-M3-Embedding.pdf"
    (folder / "captured_headers.json").write_text(json.dumps(seen["headers"], ensure_ascii=False, indent=2))

    runs, _ = eval_store.load_runs(folder / "runs.jsonl")
    stored = (folder / "runs.jsonl").read_text()
    assert len(runs) == 2, runs
    ok, failed = runs
    assert ok["status"] == "completed" and ok["generator"]["model"] == "fixture-local-model"
    assert ok["generator"]["endpoint"] == f"127.0.0.1:{port}" and ok["generator"]["settings"]["timeout_s"] == 60
    assert [q["status"] for q in ok["questions"]] == ["answered", "not_found"]
    q1 = ok["questions"][0]
    assert q1["answer"] == FAKE_ANSWER and q1["sources"] and isinstance(q1["generate_s"], float)
    assert q1["prompt_sha256"] == preview["requests"][0]["prompt_sha256"], "prompt hash preflight-тай таарахгүй"
    meta = q1["response_meta"]
    assert meta["response_model"] == "fixture-local-model" and meta["finish_reason"] == "stop", meta
    assert meta["usage"]["total_tokens"] == 2 and meta["system_fingerprint"] == "fp_fixture"
    assert ok["corpus"]["chunks_sha256"] == preview["corpus"]["chunks_sha256"]
    assert failed["status"] == "failed" and failed["questions"][0]["http_status"] == 502
    assert "sk-fixt" not in stored and "fixture-not-a-real-key" not in stored, "түлхүүр хадгалагдсан"
    assert seen["requests"] == 2, seen["requests"]  # not_found асуулт model дуудаагүй
    payload = _payload(folder / "report.html")
    assert [r["run_id"] for r in payload["runs"]] == [ok["run_id"], failed["run_id"]]
    print(f"OK openai-path: preflight API дуудаагүй ба payload бодит хүсэлттэй яг ижил; буруу corpus → зогссон, "
          f"run бичээгүй; хариулт+metadata+prompt hash хадгалагдсан; 401 → failed + далдалсан; "
          f"сервер {seen['requests']} хүсэлт авсан → {folder / 'report.html'}")


if __name__ == "__main__":
    main()
