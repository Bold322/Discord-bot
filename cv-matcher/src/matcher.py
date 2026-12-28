"""CV ба зарын skill-ийг харьцуулж дутууг гаргаад 🔴 under / 🟢 match / 🔵 over дүгнэлт өгнө (энэ хэсэг нь ML биш, дүрэм)."""

import re
import sys

from extract import YEARS_RE, SkillExtractor

LEVELS = {
    "intern": 0, "дадлагажигч": 0, "junior": 1, "middle": 2, "mid-level": 2,
    "senior": 3, "ахлах": 3, "lead": 4, "тэргүүлэх": 4, "principal": 4,
}
LEVEL_RE = re.compile(r"\b(" + "|".join(map(re.escape, LEVELS)) + r")\b", re.IGNORECASE)


def collect(items):
    out = {}
    for it in items:
        key = it["skill"].casefold()
        cur = out.setdefault(key, {"name": it["skill"], "years": None, "optional": True})
        if it["years"] is not None:
            cur["years"] = max(cur["years"] or 0, it["years"])
        cur["optional"] = cur["optional"] and it["optional"]
    return out


def max_years(text):
    ys = [int(m.group(1)) for m in YEARS_RE.finditer(text)]
    return max(ys) if ys else None


def level(text):
    found = [LEVELS[m.group(1).lower()] for m in LEVEL_RE.finditer(text)]
    return max(found) if found else None


def analyze(cv_text, job_text, ext):
    cv, job = collect(ext.extract(cv_text)), collect(ext.extract(job_text))
    required = {k: v for k, v in job.items() if not v["optional"]}
    optional = {k: v for k, v in job.items() if v["optional"]}

    missing_req = [v["name"] for k, v in required.items() if k not in cv]
    missing_opt = [v["name"] for k, v in optional.items() if k not in cv]
    short = [(v["name"], cv[k]["years"], v["years"]) for k, v in required.items()
             if k in cv and v["years"] and cv[k]["years"] is not None and cv[k]["years"] < v["years"]]
    extra = [v["name"] for k, v in cv.items() if k not in job]
    coverage = (len(required) - len(missing_req)) / len(required) if required else 1.0

    cv_years, job_years = max_years(cv_text), max_years(job_text)
    cv_level, job_level = level(cv_text), level(job_text)
    level_gap = cv_level - job_level if cv_level is not None and job_level is not None else 0

    reasons = []
    if coverage < 0.8 or short:
        verdict = "🔴 Under-qualified"
        if coverage < 0.8:
            reasons.append(f"Заавал шаардлагатай skill-ийн {coverage:.0%}-ийг л хангаж байна")
        for name, have, need in short:
            reasons.append(f"{name}: {have} жилийн туршлагатай, {need}+ жил шаардлагатай")
    else:
        if level_gap >= 2:
            reasons.append(f"Түвшин: CV {cv_level}, зар {job_level} (0=intern … 4=lead)")
        if cv_years and job_years and cv_years >= 2 * job_years and cv_years - job_years >= 3:
            reasons.append(f"Туршлага: CV {cv_years} жил, зар {job_years}+ жил")
        if len(extra) >= max(3, len(job)) and level_gap >= 1:
            reasons.append(f"Зарт огт хэрэглэгдэхгүй {len(extra)} skill байна")
        verdict = "🔵 Over-qualified" if reasons else "🟢 Match"
        if not reasons:
            reasons.append(f"Заавал шаардлагатай skill-ийн {coverage:.0%}-ийг хангаж байна")

    return {
        "verdict": verdict, "reasons": reasons, "coverage": coverage,
        "missing_required": missing_req, "missing_optional": missing_opt,
        "extra": extra, "cv_skills": cv, "job_skills": job,
    }


def print_report(r):
    print(f"\n{r['verdict']}")
    for x in r["reasons"]:
        print("  -", x)
    print("\nЗарын шаардлага:", ", ".join(
        f"{v['name']}{' (' + str(v['years']) + '+ жил)' if v['years'] else ''}{' [давуу тал]' if v['optional'] else ''}"
        for v in r["job_skills"].values()))
    print("CV-ийн skill   :", ", ".join(
        f"{v['name']}{' (' + str(v['years']) + ' жил)' if v['years'] else ''}" for v in r["cv_skills"].values()))
    print("\nДутуу (заавал)    :", ", ".join(r["missing_required"]) or "—")
    print("Дутуу (давуу тал) :", ", ".join(r["missing_optional"]) or "—")
    print("Илүү (зарт хэрэггүй):", ", ".join(r["extra"]) or "—")


if __name__ == "__main__":
    ext = SkillExtractor()
    cv_text = open(sys.argv[1], encoding="utf-8").read()
    for job_path in sys.argv[2:]:
        print("\n" + "=" * 60 + f"\n{job_path}")
        print_report(analyze(cv_text, open(job_path, encoding="utf-8").read(), ext))
