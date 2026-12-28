"""Zangia-ийн ажлын зарын өгүүлбэрт гараар тэмдэглэсэн ур чадварын мөрүүдийг тэмдэгтийн span болгон хөрвүүлж, зараар нь dev/test болгон хуваана."""

# Ажиллуулах:
#   python3 scrape/label_zangia.py            # zangia_labeled.jsonl үүсгэнэ
#   python3 scrape/label_zangia.py --show 15  # мөн санамсаргүй 15 өгүүлбэрийг хэвлэнэ

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REAL = ROOT / "data" / "real"
SENTS = REAL / "job_sentences.jsonl"
RAW = REAL / "zangia_labels_raw.jsonl"
OUT = REAL / "zangia_labeled.jsonl"


def is_ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def occurrences(text: str, skill: str) -> list[tuple[int, int]]:
    # Үгийн хил шалгана: өмнө нь үсэг/тоо байж болохгүй, ард нь латин үсэг/тоо байж болохгүй
    # (кирилл нөхцөл залгавар, жишээ нь "SQL-ийн", "Pythonоор" зөвшөөрөгдөнө)
    found = []
    start = text.find(skill)
    while start != -1:
        end = start + len(skill)
        before_ok = start == 0 or not text[start - 1].isalnum()
        after_ok = end == len(text) or not is_ascii_alnum(text[end])
        if before_ok and after_ok:
            found.append((start, end))
        start = text.find(skill, start + 1)
    return found


def to_spans(i: int, text: str, skills: list[str]) -> list[list[int]]:
    # Бүх тохиолдлыг цуглуулж, урт span-ыг түрүүлж сонгоод давхцсан богиныг хаяна
    cands = []
    for sk in skills:
        occ = occurrences(text, sk)
        if not occ:
            sys.exit(f"АЛДАА: мөр {i}: '{sk}' текстэд (үгийн хилтэй) олдсонгүй: {text!r}")
        cands += [(s, e, sk) for s, e in occ]
    cands.sort(key=lambda c: (-(c[1] - c[0]), c[0]))
    chosen = []
    for s, e, sk in cands:
        if all(e <= cs or s >= ce for cs, ce, _ in chosen):
            chosen.append((s, e, sk))
    # Нэг ч span авч чадаагүй ур чадвар байвал шошго буруу гэсэн үг
    for sk in skills:
        if not any(c[2] == sk for c in chosen):
            sys.exit(f"АЛДАА: мөр {i}: '{sk}' бүх тохиолдол нь урт span-д давхцсан: {text!r}")
    return sorted([s, e] for s, e, _ in chosen)


def main() -> None:
    sents = [json.loads(l) for l in SENTS.open(encoding="utf-8")]
    raw = {}
    for l in RAW.open(encoding="utf-8"):
        r = json.loads(l)
        raw[r["i"]] = r["skills"]
    if set(raw) != set(range(len(sents))):
        sys.exit(f"АЛДАА: raw шошго {len(raw)} мөр, өгүүлбэр {len(sents)} мөр — таарахгүй байна")

    # Зарын түвшинд хуваана (өгүүлбэрээр биш) — нэг зарын өгүүлбэрүүд нэг талд үлдэнэ
    ids = sorted({s["source_id"] for s in sents})
    split = {sid: ("dev" if k % 2 == 0 else "test") for k, sid in enumerate(ids)}

    rows = []
    for i, s in enumerate(sents):
        spans = to_spans(i, s["text"], raw[i])
        rows.append({"source_id": s["source_id"], "text": s["text"], "spans": spans,
                     "split": split[s["source_id"]]})

    with OUT.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    n_span = sum(len(r["spans"]) for r in rows)
    print(f"{len(rows)} өгүүлбэр, {sum(1 for r in rows if r['spans'])} нь ур чадвартай, "
          f"{n_span} span -> {OUT.relative_to(ROOT)}")
    for sp in ("dev", "test"):
        part = [r for r in rows if r["split"] == sp]
        print(f"  {sp}: {len(part)} өгүүлбэр, {len({r['source_id'] for r in part})} зар, "
              f"{sum(len(r['spans']) for r in part)} span")

    # Шалгалт: санамсаргүй өгүүлбэрийг span-ынх нь текстийн хамт хэвлэнэ
    if "--show" in sys.argv:
        k = int(sys.argv[sys.argv.index("--show") + 1])
        rng = random.Random(0)
        labeled = [r for r in rows if r["spans"]]
        for r in rng.sample(labeled, min(k, len(labeled))):
            print("\n", r["text"])
            print("   ->", [r["text"][s:e] for s, e in r["spans"]])


if __name__ == "__main__":
    main()
