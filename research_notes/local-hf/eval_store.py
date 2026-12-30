"""Локал RAG туршилтын ажиллуулалт бүрийг JSONL-д хадгалж, түүхийг HTML тайлан болгоно (зөвхөн stdlib).

Файл: research_notes/local-hf/eval-runs/runs.jsonl — нэг мөр = нэг ажиллуулалт (schema 1).
Тайлан: research_notes/local-hf/eval-runs/report.html — өгөгдлийг дотроо агуулдаг, сервергүй нээгдэнэ.

    python research_notes/local-hf/eval_store.py render [--runs runs.jsonl] [--out report.html]

Accuracy тооцохгүй: ground truth байхгүй. Зөвхөн хадгалагдсан баримтыг (хариулт, эх сурвалж, оноо, хугацаа) харуулна.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS_DIR = HERE / "eval-runs"
TEMPLATE = HERE / "eval_viewer.html"
SCHEMA = 1

# Алдааны мессежид түлхүүрийн хэсэг (жишээ нь OpenAI-ийн "sk-abc***xyz") орж ирж болно: хадгалахаас өмнө далдална.
_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-*]{6,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}"),
    re.compile(r"(?i)\b(api[_-]?key|password|secret|token)(\s*[=:]\s*)\S+"),
    re.compile(r"(postgres(?:ql)?://[^:/\s]+):[^@\s]+@"),
]


def redact(text: str | None, *, strict: bool = False) -> str | None:
    """strict=True (алдааны мессеж): `token: ...` маягийн key=value-г ч далдална.
    Хариултад үүнийг хэрэглэхгүй: "token: 8192" гэх мэт жинхэнэ агуулга эвдэрнэ."""
    if text is None:
        return None
    text = _SECRET_PATTERNS[0].sub("[REDACTED]", text)
    text = _SECRET_PATTERNS[1].sub(r"\1[REDACTED]", text)
    if strict:
        text = _SECRET_PATTERNS[2].sub(r"\1\2[REDACTED]", text)
    return _SECRET_PATTERNS[3].sub(r"\1:[REDACTED]@", text)


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def git_info(repo: Path) -> dict:
    def run(*args: str) -> str:
        try:
            return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                                  timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    return {"branch": run("branch", "--show-current") or None,
            "commit": run("rev-parse", "--short", "HEAD") or None,
            "dirty": bool(run("status", "--porcelain"))}


def system_load() -> dict:
    """Ачааллын агшин зураг: load average, CPU-гаар тэргүүлэх процессын нэр, Blender ажиллаж буй эсэх.
    Зөвхөн уншина: ямар ч процессыг зогсоохгүй, тэргүүлэхийг өөрчлөхгүй."""
    ps = subprocess.run(["ps", "-Ao", "pid=,pcpu=,comm="], capture_output=True, text=True).stdout.splitlines()
    procs = []
    for line in ps:
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and int(parts[0]) != os.getpid():
            procs.append((float(parts[1]), parts[2].rsplit("/", 1)[-1]))
    procs.sort(reverse=True)
    blender = sorted({name for _, name in procs if "blender" in name.lower()})
    pressure = subprocess.run(["memory_pressure", "-Q"], capture_output=True, text=True).stdout
    m = re.search(r"free percentage:\s*(\d+)%", pressure)
    return {"at": now_iso(), "loadavg": [round(x, 2) for x in os.getloadavg()], "ncpu": os.cpu_count(),
            "top": [{"name": n, "cpu_pct": c} for c, n in procs[:5]],
            "blender_processes": blender, "memory_free_pct": int(m.group(1)) if m else None}


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def append_run(run: dict, runs_file: Path) -> None:
    """Нэг ажиллуулалтыг нэг мөрөөр нэмнэ. Өмнөх мөрүүдийг хэзээ ч дахин бичихгүй."""
    run = {"schema": SCHEMA, **run}
    for q in run.get("questions", []):
        q["answer"] = redact(q.get("answer"))
        q["error"] = redact(q.get("error"), strict=True)
    run["error"] = redact(run.get("error"), strict=True)
    append_record(run, runs_file)


def append_record(record: dict, path: Path) -> None:
    """Ямар ч төрлийн бичлэгийг JSONL-ийн төгсгөлд нэмнэ (append-only)."""
    record = {"schema": SCHEMA, **record}
    if "error" in record:
        record["error"] = redact(record["error"], strict=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    gitignore = path.parent / ".gitignore"
    if not gitignore.exists():  # үр дүн санамсаргүй commit-д орохоос сэргийлнэ
        gitignore.write_text("# Локал туршилтын үр дүн. Commit хийх бол энэ файлыг устга.\n*\n")
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def load_benchmarks(path: Path) -> tuple[list[dict], list[str]]:
    records, warnings = [], []
    if not path.exists():
        return records, warnings
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            assert rec.get("schema") == SCHEMA and rec.get("kind") == "retrieval_benchmark_rerun"
        except (json.JSONDecodeError, AssertionError):
            warnings.append(f"{path.name}:{number} уншигдсангүй, алгаслаа")
            continue
        records.append(rec)
    return records, warnings


def load_runs(runs_file: Path) -> tuple[list[dict], list[str]]:
    """Эвдэрсэн мөрийг алгасаж, анхааруулга болгон буцаана (зохиож нөхөхгүй)."""
    runs, warnings = [], []
    if not runs_file.exists():
        return runs, warnings
    for number, line in enumerate(runs_file.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            run = json.loads(line)
        except json.JSONDecodeError as exc:
            warnings.append(f"{runs_file.name}:{number} уншигдсангүй ({exc.msg})")
            continue
        if not isinstance(run, dict) or run.get("schema") != SCHEMA or "run_id" not in run:
            warnings.append(f"{runs_file.name}:{number} schema {SCHEMA} биш тул алгаслаа")
            continue
        runs.append(run)
    return runs, warnings


# ---------- Өмнөх бодит үр дүнг импортлох (benchmark.py-ийн results.txt) ----------

_RET_LINE = re.compile(r"^(mn→mn|mn→en|latin→both) n (\d+) top1 (\d+) top5 (\d+) top5@0\.50 (\d+) ranks \[([\d, ]*)\]$")
_DIM_LINE = re.compile(r"^dim (\d+) median_ms ([\d.]+) absent_max \[([\d., ]*)\]$")
_SECTIONS = {"bge", "e5", "cv"}


def sha256_file(path: Path) -> str:
    import hashlib
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def parse_benchmark_section(text: str, section: str = "bge") -> dict:
    """results.txt-ийн нэг хэсгийг задлана. Мөр дутуу/буруу бол ValueError: тоог хэзээ ч таамаглаж нөхөхгүй."""
    lines, inside = [], False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped in _SECTIONS or stripped.startswith("Local baseline"):
            inside = stripped == section
            continue
        if inside and stripped:
            lines.append(stripped)
    if not lines:
        raise ValueError(f"'{section}' хэсэг олдсонгүй")
    datasets, summary = [], None
    for line in lines:
        if m := _RET_LINE.match(line):
            name, n, top1, top5, hit, ranks = m.groups()
            ranks = [int(x) for x in ranks.split(",") if x.strip()]
            n, top1, top5, hit = int(n), int(top1), int(top5), int(hit)
            if len(ranks) != n or top1 != ranks.count(1) or top5 != sum(r <= 5 for r in ranks) or hit > top5:
                raise ValueError(f"дотоод зөрчилтэй мөр: {line}")
            datasets.append({"name": name, "n": n, "top1": top1, "top5": top5, "top5_at_050": hit, "ranks": ranks})
        elif m := _DIM_LINE.match(line):
            summary = {"dim": int(m.group(1)), "median_query_ms": float(m.group(2)),
                       "absent_max": [float(x) for x in m.group(3).split(",") if x.strip()]}
        else:
            raise ValueError(f"танигдаагүй мөр: {line}")
    if len(datasets) != 3 or summary is None:
        raise ValueError(f"хүлээсэн 3 dataset + dim мөр байх ёстой, олдсон: {len(datasets)} dataset, dim={'тийм' if summary else 'үгүй'}")
    return {"raw_lines": lines, "datasets": datasets, **summary}


def _benchmark_model(benchmark_py: Path, section: str) -> str | None:
    if not benchmark_py.exists():
        return None
    m = re.search(rf'"{section}": \("([^"]+)", "([0-9a-f]+)", \{{\s*"{section}\.json": \("[^"]+", "[0-9a-f]+"\),\s*'
                  rf'"{section}\.onnx": \("([^"]+)"', benchmark_py.read_text())
    return f"{m.group(1)}@{m.group(2)[:8]} {m.group(3)}" if m else None


def import_benchmark(path: Path, imports_file: Path, repo: Path, section: str = "bge") -> dict:
    """results.txt-ийн хэсгийг эх сурвалжийн мэдээлэлтэй нь нэмнэ. Ижил sha256 өмнө орсон бол дахин нэмэхгүй."""
    path = path.resolve()
    sha = sha256_file(path)
    existing, _ = load_imports(imports_file)
    for rec in existing:
        if rec["source"]["sha256"] == sha and rec["section"] == section:
            return {**rec, "_skipped": True}
    try:
        rel = str(path.relative_to(repo.resolve()))
    except ValueError:
        rel = None
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
    tracked = bool(rel and git("ls-files", "--", rel))
    record = {
        "schema": SCHEMA, "kind": "retrieval_benchmark", "import_id": new_run_id(), "imported_at": now_iso(),
        "section": section,
        "source": {"path": str(path), "repo_path": rel, "sha256": sha, "git_tracked": tracked,
                   "git_commit": git("log", "-1", "--format=%h", "--", rel) if tracked else None,
                   "git_commit_date": git("log", "-1", "--format=%cI", "--", rel) if tracked else None,
                   "modified_since_commit": bool(git("status", "--porcelain", "--", rel)) if tracked else None},
        "producer": "research_notes/local-hf/benchmark.py",
        "model": _benchmark_model(path.parent / "benchmark.py", section),
        "parse_status": "ok", "parse_error": None, "result": None,
        "notes": "Зөвхөн retrieval (зөв баримт олох). Хариулт үүсгээгүй. Нийлэг баримт/асуулт.",
    }
    try:
        record["result"] = parse_benchmark_section(path.read_text(encoding="utf-8"), section)
    except (ValueError, UnicodeDecodeError) as exc:
        record["parse_status"] = "error"
        record["parse_error"] = str(exc)[:500]
    imports_file.parent.mkdir(parents=True, exist_ok=True)
    with imports_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def load_imports(imports_file: Path) -> tuple[list[dict], list[str]]:
    records, warnings = [], []
    if not imports_file.exists():
        return records, warnings
    for number, line in enumerate(imports_file.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            assert rec.get("schema") == SCHEMA and "import_id" in rec
        except (json.JSONDecodeError, AssertionError):
            warnings.append(f"{imports_file.name}:{number} уншигдсангүй, алгаслаа")
            continue
        records.append(rec)
    return records, warnings


def verify_import(rec: dict) -> dict:
    """Тайлан үүсгэх үед эх файл импортолсон үеийнхтэйгээ ижил хэвээр байгаа эсэхийг шалгана."""
    path = Path(rec["source"]["path"])
    if not path.exists():
        status = "missing"
    elif sha256_file(path) != rec["source"]["sha256"]:
        status = "changed"
    else:
        status = "verified"
    return {**rec, "verification": status, "verified_at": now_iso()}


def scan_sources(repo: Path, runs: list[dict]) -> list[dict]:
    """Хайсан эх сурвалж бүрийг үнэн төлөвөөр нь жагсаана (үр дүн агуулаагүйг ч)."""
    out = []

    def add(path: str, kind: str, status: str, note: str) -> None:
        out.append({"path": path, "kind": kind, "status": status, "note": note})

    real = sum(1 for r in runs if r.get("generator", {}).get("kind") != "capture"
               and any(q.get("status") == "answered" for q in r.get("questions", [])))
    add("research_notes/local-hf/eval-runs/runs.jsonl", "ask_local.py ажиллуулалт",
        "found" if runs else "empty",
        f"{len(runs)} ажиллуулалт; generator хариулт үүсгэсэн нь {real}")
    results = repo / "research_notes/local-hf/results.txt"
    add("research_notes/local-hf/results.txt", "benchmark.py гаралт", "found" if results.exists() else "missing",
        "bge хэсгийг импортолно; e5, cv хэсэг энэ тайлангийн хүрээнд биш")
    cache = repo / "rag-worker/.pytest_cache/v/cache/lastfailed"
    if cache.exists():
        mtime = datetime.fromtimestamp(cache.stat().st_mtime).isoformat(timespec="seconds")
        add("rag-worker/.pytest_cache", "pytest кэш", "no_results",
            f"lastfailed={cache.read_text().strip() or '?'} ({mtime}); тест тус бүрийн үр дүн, хугацаа хадгалдаггүй тул импортлоогүй")
    else:
        add("rag-worker/.pytest_cache", "pytest кэш", "missing", "")
    report = repo / "reports/local-huggingface-m4.md"
    add("reports/local-huggingface-m4.md", "бичсэн тайлан", "not_raw" if report.exists() else "missing",
        "results.txt-ээс бичсэн дүгнэлт, анхдагч гаралт биш тул импортлоогүй")
    logs = sorted(p.name for p in (repo / "cv-matcher").glob("*.log"))
    add("cv-matcher/*.log", "CV загварын лог", "out_of_scope" if logs else "missing",
        f"{len(logs)} файл; RAG биш")
    add("ask_local.py-ийн өмнөх терминал гаралт", "консол", "not_saved",
        "Автомат хадгалалт нэмэхээс өмнөх ажиллуулалтууд зөвхөн терминалд хэвлэгдсэн; сэргээх эх сурвалж алга")
    return out


def render(runs_file: Path, out: Path, template: Path = TEMPLATE, repo: Path | None = None) -> Path:
    runs, warnings = load_runs(runs_file)
    imports, import_warnings = load_imports(runs_file.parent / "imports.jsonl")
    benchmarks, bench_warnings = load_benchmarks(runs_file.parent / "benchmarks.jsonl")
    payload = {"generated_at": now_iso(), "source": str(runs_file),
               "warnings": warnings + import_warnings + bench_warnings,
               "runs": runs, "imports": [verify_import(r) for r in imports], "benchmarks": benchmarks,
               "sources": scan_sources(repo, runs) if repo else []}
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")  # </script>-ээр таслагдахаас хамгаална
    html = template.read_text(encoding="utf-8").replace("/*__EVAL_DATA__*/null", data, 1)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(html, encoding="utf-8")
    tmp.replace(out)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("render", help="runs.jsonl (+ imports.jsonl) → report.html")
    r.add_argument("--runs", type=Path, default=RUNS_DIR / "runs.jsonl")
    r.add_argument("--out", type=Path, default=RUNS_DIR / "report.html")
    i = sub.add_parser("import-benchmark", help="benchmark.py-ийн results.txt-ийн хэсгийг импортлоно")
    i.add_argument("file", type=Path)
    i.add_argument("--section", default="bge", choices=["bge"])
    i.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    args = parser.parse_args()
    repo = HERE.parents[1]
    if args.command == "import-benchmark":
        rec = import_benchmark(args.file, args.runs_dir / "imports.jsonl", repo, args.section)
        print("алгаслаа (ижил sha256 өмнө импортлогдсон)" if rec.get("_skipped") else "импортоллоо",
              rec["import_id"], rec["parse_status"], rec["parse_error"] or "", rec["source"]["sha256"][:12])
        args.runs = args.runs_dir / "runs.jsonl"
        args.out = args.runs_dir / "report.html"
    out = render(args.runs, args.out, repo=repo)
    runs, warnings = load_runs(args.runs)
    print(f"{len(runs)} ажиллуулалт → {out}")
    for w in warnings:
        print("анхааруулга:", w)


if __name__ == "__main__":
    main()
