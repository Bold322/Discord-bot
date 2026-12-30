"""Өмнөх бодит retrieval benchmark-ийг (benchmark.py, results.txt) өөрчлөлтгүй кодоор нь локал загваруудаар давтана.

- Өгөгдөл, metrics: benchmark.py-ийн CASES/ABSENT ба `retrieve()` функцийг шууд дуудна (хуулбар биш).
- Загварыг татахгүй: диск дээрх файлуудыг sha256-аар нь шалгаад ашиглана.
- Загваруудыг нэг сессэд ээлжлэн давтаж хэмжинэ; давталт бүрийн өмнө/дараа системийн ачааллыг тэмдэглэнэ
  (Blender render зэрэг өөр процессыг зогсоохгүй, зөвхөн бүртгэнэ).
- Үр дүн eval-runs/benchmarks.jsonl-д нэмэгдэж, report.html шинэчлэгдэнэ.

    python rerun_benchmark.py --model int8=<bge.onnx,bge.json хавтас> --model fp32=<model.onnx,tokenizer.json хавтас>
"""
from __future__ import annotations

import argparse
import contextlib
import io
import os
import platform
import subprocess
import sys
from pathlib import Path
from time import perf_counter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import benchmark  # noqa: E402  (өмнөх benchmark-ийн код, өгөгдөл)
import eval_store  # noqa: E402

import numpy  # noqa: E402
import onnxruntime as ort  # noqa: E402
import tokenizers  # noqa: E402
from tokenizers import Tokenizer  # noqa: E402

REPO = HERE.parents[1]
LAYOUTS = {  # хавтас дахь файлын нэр: Xenova-г benchmark.py-ийн нэрээр, BAAI-г репоны нэрээр хадгалсан
    "int8": ("bge.onnx", "bge.json", "Xenova/bge-m3@4de13258 onnx/model_int8.onnx"),
    "fp32": ("model.onnx", "tokenizer.json", "BAAI/bge-m3@5617a9f6 onnx/model.onnx (+ model.onnx_data)"),
}


system_load = eval_store.system_load


def describe_model(label: str, folder: Path) -> dict:
    onnx_name, tok_name, source = LAYOUTS[label]
    files = {onnx_name: folder / onnx_name, tok_name: folder / tok_name}
    if (folder / "model.onnx_data").exists():
        files["model.onnx_data"] = folder / "model.onnx_data"
    return {"label": label, "source": source, "folder": str(folder),
            "sha256": {name: eval_store.sha256_file(path) for name, path in files.items()}}


def load_model(desc: dict) -> dict:
    """Давталт бүрт шинээр ачаална: хоёр загварыг зэрэг санах ойд барихгүй (render зэрэг бусад ажилд зай үлдээнэ)."""
    folder = Path(desc["folder"])
    onnx_name, tok_name, _ = LAYOUTS[desc["label"]]
    files = {onnx_name: folder / onnx_name, tok_name: folder / tok_name}
    started = perf_counter()
    tok = Tokenizer.from_file(str(files[tok_name]))
    tok.no_truncation()  # benchmark.run()-тай ижил
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4  # benchmark.run()-тай ижил
    session = ort.InferenceSession(str(files[onnx_name]), opts, providers=["CPUExecutionProvider"])
    return {**desc, "load_s": round(perf_counter() - started, 2), "tok": tok, "session": session}


def run_once(model: dict) -> dict:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        benchmark.retrieve("bge", model["tok"], model["session"])
    raw = buf.getvalue()
    return {"raw": raw, "parsed": eval_store.parse_benchmark_section("bge\n" + raw, "bge")}


def deltas(base: dict, cur: dict) -> dict:
    by_name = {d["name"]: d for d in base["datasets"]}
    out = []
    for d in cur["datasets"]:
        b = by_name[d["name"]]
        out.append({"name": d["name"], **{k: d[k] - b[k] for k in ("top1", "top5", "top5_at_050")},
                    "rank_changes": [{"query": i, "base": rb, "cur": rc} for i, (rb, rc) in
                                     enumerate(zip(b["ranks"], d["ranks"])) if rb != rc]})
    return {"datasets": out, "absent_max": [round(c - b, 6) for b, c in zip(base["absent_max"], cur["absent_max"])]}


def comparability(model: dict, baseline: dict | None, benchmark_sha: str, bench_clean: bool,
                  results_commit: str | None, bench_commit: str | None, loads: list[dict]) -> list[dict]:
    expected = benchmark.FILES["bge"][2]
    checks = []

    def add(item, status, evidence):
        checks.append({"item": item, "status": status, "evidence": evidence})

    add("Тест өгөгдөл (CASES 12, ABSENT 4)", "ok" if bench_clean and bench_commit == results_commit else "unknown",
        f"benchmark.py sha256 {benchmark_sha[:12]}…, commit {bench_commit}, results.txt commit {results_commit}, "
        f"{'өөрчлөгдөөгүй' if bench_clean else 'commit-оос өөрчлөгдсөн'}")
    add("Metrics код", "ok", "benchmark.retrieve()-г шууд дуудсан (top1/top5/top5@0.50/ranks/absent_max/median_ms)")
    tok_name = LAYOUTS[model["label"]][1]
    add("Tokenizer", "ok" if model["sha256"][tok_name] == expected["bge.json"][1] else "differs",
        f"sha256 {model['sha256'][tok_name][:12]}… (baseline {expected['bge.json'][1][:12]}…)")
    onnx_name = LAYOUTS[model["label"]][0]
    same_weights = model["sha256"][onnx_name] == expected["bge.onnx"][1]
    add("Загварын жин", "ok" if same_weights else "differs",
        f"{model['source']}; sha256 {model['sha256'][onnx_name][:12]}… "
        + ("= baseline" if same_weights else f"≠ baseline {expected['bge.onnx'][1][:12]}… (харьцуулалтын зорилго)"))
    add("Runtime", "ok_reported",
        f"одоо onnxruntime {ort.__version__}, tokenizers {tokenizers.__version__}, numpy {numpy.__version__}, "
        f"Python {platform.python_version()}; baseline: тайланд ONNX Runtime 1.32.0, скриптэд tokenizers==0.22.2")
    add("CPU, урсгал", "ok_reported", "CPUExecutionProvider, intra_op_num_threads=4 (benchmark.run()-тай ижил); "
        "одоо Apple M4, baseline тайланд Apple M4")
    max_load = max(l["loadavg"][0] for l in loads)
    blender = sorted({p for l in loads for p in l["blender_processes"]})
    add("Хугацаа хэмжих нөхцөл", "not_comparable",
        f"baseline-ийн үеийн ачаалал хадгалагдаагүй; одоо 1 мин load avg дээд тал нь {max_load}"
        + (f", Blender ажиллаж байсан ({', '.join(blender)})" if blender else "")
        + " → median_ms-ийг baseline-тай шууд харьцуулахгүй; зөвхөн энэ сессийн загваруудыг хооронд нь")
    if baseline is None:
        add("Baseline импорт", "missing", "баталгаажсан results.txt импорт олдсонгүй")
    return checks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", action="append", required=True, help="label=хавтас (label: int8, fp32)")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--runs-dir", type=Path, default=eval_store.RUNS_DIR)
    parser.add_argument("--label", default="")
    args = parser.parse_args()

    git = lambda *a: subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
    bench_rel = "research_notes/local-hf/benchmark.py"
    bench_sha = eval_store.sha256_file(REPO / bench_rel)
    bench_clean = not git("status", "--porcelain", "--", bench_rel)
    bench_commit = git("log", "-1", "--format=%h", "--", bench_rel) or None
    results_commit = git("log", "-1", "--format=%h", "--", "research_notes/local-hf/results.txt") or None

    imports, _ = eval_store.load_imports(args.runs_dir / "imports.jsonl")
    verified = [eval_store.verify_import(r) for r in imports if r.get("kind") == "retrieval_benchmark"]
    verified = [r for r in verified if r["verification"] == "verified" and r["parse_status"] == "ok"]
    baseline = verified[-1] if verified else None

    run = {"run_id": eval_store.new_run_id(), "kind": "retrieval_benchmark_rerun", "started_at": eval_store.now_iso(),
           "label": args.label, "status": "running", "error": None, "git": eval_store.git_info(REPO),
           "protocol": {"code": bench_rel, "function": "benchmark.retrieve", "benchmark_sha256": bench_sha,
                        "cases": [{"doc": c[0], "query_cyrillic": c[1], "query_latin": c[2]} for c in benchmark.CASES],
                        "absent": list(benchmark.ABSENT), "repeats": args.repeats,
                        "order": "давталт бүрт загваруудын дарааллыг солино"},
           "environment": {"onnxruntime": ort.__version__, "tokenizers": tokenizers.__version__,
                           "numpy": numpy.__version__, "python": platform.python_version(),
                           "cpu": subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                                                 text=True).stdout.strip(), "ncpu": os.cpu_count(),
                           "provider": "CPUExecutionProvider", "intra_op_num_threads": 4},
           "baseline": None, "models": [], "load_before": system_load()}
    if baseline:
        run["baseline"] = {"import_id": baseline["import_id"], "source": baseline["source"]["repo_path"],
                           "git_commit": baseline["source"]["git_commit"], "model": baseline["model"],
                           "result": baseline["result"], "measured_at": baseline["source"]["git_commit_date"],
                           "load": None}
    started_run = perf_counter()
    try:
        models = []
        for spec in args.model:
            label, folder = spec.split("=", 1)
            models.append(describe_model(label, Path(folder).expanduser()))
        results = {m["label"]: [] for m in models}
        for rep in range(args.repeats):
            order = models if rep % 2 == 0 else list(reversed(models))
            for desc in order:
                m = load_model(desc)
                before = system_load()
                t = perf_counter()
                out = run_once(m)
                wall = round(perf_counter() - t, 2)
                load_s = m["load_s"]
                del m  # session-ийг чөлөөлнө
                results[desc["label"]].append({"repeat": rep + 1, "wall_s": wall, "model_load_s": load_s,
                                            "median_ms": out["parsed"]["median_query_ms"], "raw": out["raw"],
                                            "parsed": out["parsed"], "load_before": before,
                                            "load_after": system_load()})
                print(f"rep {rep + 1} {desc['label']}: median {out['parsed']['median_query_ms']} ms, "
                      f"load {before['loadavg'][0]}, blender {before['blender_processes'] or '-'}", flush=True)
        for m in models:
            reps = results[m["label"]]
            first = reps[0]["parsed"]
            stable = all(r["parsed"]["datasets"] == first["datasets"] and r["parsed"]["absent_max"] == first["absent_max"]
                         for r in reps)
            loads = [x for r in reps for x in (r["load_before"], r["load_after"])]
            entry = {"label": m["label"], "source": m["source"], "folder": m["folder"], "sha256": m["sha256"],
                     "result": first, "deterministic_across_repeats": stable,
                     "repeats": [{k: v for k, v in r.items() if k != "parsed"} for r in reps],
                     "median_ms_per_repeat": [r["median_ms"] for r in reps],
                     "comparability": comparability(m, baseline, bench_sha, bench_clean, results_commit,
                                                    bench_commit, loads),
                     "delta_vs_baseline": deltas(baseline["result"], first) if baseline else None}
            run["models"].append(entry)
        if len(run["models"]) == 2:
            a, b = run["models"]
            run["pairwise"] = {"a": a["label"], "b": b["label"], "delta_b_minus_a": deltas(a["result"], b["result"]),
                               "note": "Нэг сесс, ээлжилсэн давталт: хугацааг хооронд нь харьцуулж болно (ачаалал адил биш байж болно)."}
        run["status"] = "completed"
    except Exception as exc:
        run["status"] = "failed"
        run["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        run["load_after"] = system_load()
        run["finished_at"] = eval_store.now_iso()
        run["duration_s"] = round(perf_counter() - started_run, 2)
        eval_store.append_record(run, args.runs_dir / "benchmarks.jsonl")
        report = eval_store.render(args.runs_dir / "runs.jsonl", args.runs_dir / "report.html", repo=REPO)
        print(f"хадгаллаа: {args.runs_dir / 'benchmarks.jsonl'} ({run['status']}) · тайлан: {report}")


if __name__ == "__main__":
    main()
