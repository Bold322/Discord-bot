"""Zangia.mn-ээс IT/программ хангамж/дата/дизайны ажлын зарыг robots.txt-ийн дагуу эелдгээр татаж, хувийн мэдээллийг арилгаад jobs.jsonl болон job_sentences.jsonl болгон хадгална."""

# Ажиллуулах:
#   uv run --no-project --with httpx --with beautifulsoup4 python scrape/zangia.py fetch
#   uv run --no-project --with httpx --with beautifulsoup4 python scrape/zangia.py build

import hashlib
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "zangia"
OUT = ROOT / "data" / "real"
BASE = "https://www.zangia.mn"
UA = "cv-matcher-research/0.1"
DELAY = 2.5          # хүсэлт хоорондын завсар (сек)
TOTAL_CAP = 400      # нийт хүсэлтийн дээд хязгаар (бүх ажиллуулалтыг нийлүүлээд)
COUNTER = RAW / "requests.count"  # өмнөх ажиллуулалтуудын хүсэлтийн тоо

# IT салбар (branch.name_en). Бусад салбарт (Media/Design, Telecom...) гарчгаар шүүнэ
IT_BRANCH = re.compile(r"information technology|software", re.I)
# Гарчгаар IT эсэхийг таах (homepage дээр урьдчилан эрэмбэлэх, салбар өөр үед оруулах)
IT_TITLE = re.compile(
    r"програм|хөгжүүлэгч|developer|software|мэдээллийн техн|\bМТ\b|\bIT\b|дата|\bdata\b|\bAI\b|machine learning|"
    r"аналист|analyst|devops|cloud|клауд|frontend|front-end|backend|back-end|full ?stack|\bweb\b|вэб|mobile|\bios\b|android|"
    r"\bUI\b|\bUX\b|дизайнер|designer|ux/ui|ui/ux|\bQA\b|тестер|tester|cyber|кибер|мэдээллийн аюулгүй|security|"
    r"database|өгөгдл|\bERP\b|систем (?:инженер|администратор|хөгжүүл|аналист)|system (?:engineer|admin)|"
    r"сүлжээний (?:инженер|администратор)|network engineer|саппорт|support engineer|helpdesk|architect|архитектор|"
    r"product (?:manager|owner)|scrum|\b1C\b|\bSAP\b|\bBI\b|power bi",
    re.I,
)
NOT_IT_TITLE = re.compile(r"бүртгэлийн ажилтан|нягтлан|хууль|харуул|guard|хамгаалалтын ажилтан|санхүүгийн|financial|зээлийн|барилг|геолог|цахилгаан|дулаан|ус хангамж|механик|гидравлик|hydraulic|bridge|CSA|эмийн сан|тогооч|жолооч", re.I)


# ---------------- Татах ----------------

def make_client():
    import httpx
    return httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True)


class Fetcher:
    """Нэг удаад нэг хүсэлт, завсартай, кэштэй."""

    def __init__(self):
        self.client = None
        self.count = int(COUNTER.read_text()) if COUNTER.exists() else 0
        self.last = 0.0
        self.errors = 0

    def full(self):
        return self.count >= TOTAL_CAP or self.errors >= 3

    def get(self, url, path):
        if path.exists():
            return path.read_text(encoding="utf-8")
        if self.full():
            return None
        import httpx
        if self.client is None:
            self.client = make_client()
        for attempt in range(2):
            wait = (DELAY if attempt == 0 else 30) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            self.count += 1
            COUNTER.write_text(str(self.count))
            try:
                r = self.client.get(url)
                break
            except httpx.HTTPError as e:
                print(f"  алдаа ({e.__class__.__name__}) {url}", flush=True)
                r = None
        if r is None:
            # дараалсан 3 алдаа гарвал зогсоно
            self.errors += 1
            return None
        self.errors = 0
        if r.status_code != 200:
            print(f"  {r.status_code} {url}", flush=True)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.with_suffix(".err").write_text(str(r.status_code))
            if r.status_code in (429, 503):
                self.errors = 3
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(r.text, encoding="utf-8")
        return r.text


def rsc_payload(html):
    """Next.js-ийн self.__next_f.push(...) доторх өгөгдлийг нэгтгэнэ."""
    parts = re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', html)
    return "".join(json.loads('"' + p + '"') for p in parts)


def homepage_titles(html):
    s = rsc_payload(html)
    return dict(re.findall(r'"code":"([a-z0-9]{10})","title":"([^"]*)"', s))


def sitemap_codes(xml):
    return re.findall(r"<loc>https://www\.zangia\.mn/job/([a-z0-9]{10})</loc>", xml)


NOT_IT_BRANCH = re.compile(r"construction|mining|healthcare", re.I)  # барилгын архитектор г.м.


def is_it(title, branch_en=""):
    if IT_BRANCH.search(branch_en or ""):
        return True
    if NOT_IT_BRANCH.search(branch_en or ""):
        return False
    return bool(IT_TITLE.search(title or "")) and not NOT_IT_TITLE.search(title or "")


def cmd_fetch():
    f = Fetcher()
    home = f.get(BASE + "/", RAW / "home.html") or ""
    xml = f.get(BASE + "/sitemap/jobs.xml", RAW / "sitemap-jobs.xml") or ""
    titles = homepage_titles(home)
    codes = sitemap_codes(xml)
    # Эхлээд гарчгаар IT гэж харагдсан, дараа нь гарчиг нь мэдэгдэхгүй (sitemap дараалал)
    first = [c for c, t in titles.items() if is_it(t)]
    rest = [c for c in codes if c not in titles]
    queue = list(dict.fromkeys(first + rest))
    print(f"homepage: {len(titles)} гарчиг, IT {len(first)}; sitemap: {len(codes)}; дараалал {len(queue)}", flush=True)
    kept = 0
    for i, code in enumerate(queue):
        path = RAW / "job" / f"{code}.html"
        if (path.with_suffix(".err")).exists():
            continue
        html = f.get(f"{BASE}/job/{code}", path)
        if html is None:
            if f.full():
                break
            continue
        job = parse_job(html)
        if job and is_it(job["title"], job["branch_en"]):
            kept += 1
        if i % 20 == 0:
            print(f"  [{i}] хүсэлт={f.count} IT={kept}", flush=True)
    print(f"дууслаа: хүсэлт={f.count}, IT (энэ удаа уншсан)={kept}", flush=True)


# ---------------- Задлах ----------------

def parse_job(html):
    s = rsc_payload(html)
    i = s.find('"initialJob":')
    if i < 0:
        return None
    try:
        j, _ = json.JSONDecoder().raw_decode(s[i + len('"initialJob":'):])
    except ValueError:
        return None
    b = j.get("branch") or {}

    def ref(v):
        # "$1b" мэт урт текстийн заалтыг "1b:T<урт>,<текст>" мөрөөс тайлна (урт нь UTF-8 байтаар)
        if isinstance(v, str) and re.fullmatch(r"\$[0-9a-f]+", v):
            m = re.search(r"(?:^|\n)" + v[1:] + r":T([0-9a-f]+),", s)
            if m:
                return s[m.end():].encode("utf-8")[: int(m.group(1), 16)].decode("utf-8", "ignore")
            return ""
        return v or ""

    for k in ("description", "requirements", "additional"):
        j[k] = ref(j.get(k))
    return {
        "code": j.get("code"),
        "title": (j.get("title") or "").strip(),
        "company": ((j.get("company") or {}).get("name") or "").strip(),
        "branch_mn": b.get("name_mn") or "",
        "branch_en": b.get("name_en") or "",
        "description": j["description"],
        "requirements": j["requirements"],
        "additional": j["additional"],
        "salary": ((j.get("salary") or {}).get("phrase") or "").strip(),
        "skills": [x.get("name_mn") for x in j.get("skills") or [] if x.get("name_mn")],
        "benefits": [x.get("name_mn") for x in j.get("benefits") or [] if x.get("name_mn")],
        "active": j.get("isActive"),
        # contact, address, lat/lng-ийг санаатай авахгүй
    }


def html_to_lines(fragment):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(fragment, "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for tag in soup.find_all(["p", "li", "div", "h1", "h2", "h3", "h4", "tr"]):
        tag.insert_before("\n")
        tag.insert_after("\n")
    return soup.get_text().splitlines()


# ---------------- Хувийн мэдээлэл арилгах ----------------

EMAIL = re.compile(r"[\w.+-]+\s?(?:@|\(at\)|\[at\])\s?[\w-]+(?:\.[\w-]+)+", re.I)
URL = re.compile(r"(?:https?://|www\.)\S+|\b[a-z0-9-]+\.(?:mn|com|org)(?:/\S*)?\b")  # ASP.NET, Socket.io-г үлдээнэ
# +976, 8 оронтой утас (зай, зураасаар хуваасан ч)
PHONE = re.compile(r"(?:\+?976[\s-]?)?(?<![\d,.])[5-9](?:[\s-]?\d){7}(?![\d,.])")  # 5-9-өөр эхэлнэ (он биш)
HANDLE = re.compile(r"(?<![\w.])@[A-Za-z0-9_.]{3,}")
# Монгол нэр: "Б.Болд", "Б. Болд", "Болдын Сараа" (ургийн овог+нэр бол хэцүү тул эхнийх)
MN_NAME = re.compile(r"\b[А-ЯӨҮЁ]{1,2}\s?\.\s?[А-ЯӨҮЁ][а-яөүё]{2,}")
CONTACT_WORDS = re.compile(r"холбоо барих|холбогдох|лавлах|утас|утсаар|и-?мэйл|имэйл|e-?mail|mail|contact|phone|tel\b|хаяг\s*:|хаягаар", re.I)
ADDRESS = re.compile(
    r"\b(?:СБД|БЗД|ХУД|ЧД|БГД|СХД|ХХД|НД|БНД|Сүхбаатар дүүрэг|Баянзүрх дүүрэг|Хан-Уул дүүрэг|Чингэлтэй дүүрэг|"
    r"Баянгол дүүрэг|Сонгинохайрхан дүүрэг)\b|\d+\s*-?(?:р|дугаар)?\s*хороо|\d+\s*тоот|\d+\s*давхар|гудамж|"
    r"\bbuilding\b.*\bfloor\b|\bstreet\b|\bdistrict\b",
    re.I,
)


def scrub(line, stats):
    """Нэг мөрөөс хувийн мэдээллийг авч хаяна. Хоосон/утгагүй болбол None."""
    orig = line
    had_contact = False
    for rx, key in ((EMAIL, "email"), (URL, "url"), (PHONE, "phone"), (HANDLE, "handle"), (MN_NAME, "name")):
        line, n = rx.subn(" ", line)
        if n:
            stats[key] = stats.get(key, 0) + n
            had_contact = had_contact or key in ("email", "phone", "name", "handle")
    # Хаягийн мөр бүхэлдээ хаяна
    if ADDRESS.search(line):
        stats["address_line"] = stats.get("address_line", 0) + 1
        return None
    # Холбоо барих мөр: PII байсан эсвэл холбоо барих гэсэн үгтэй богино мөрийг хаяна
    if CONTACT_WORDS.search(line) and (had_contact or len(line) < 80):
        stats["contact_line"] = stats.get("contact_line", 0) + 1
        return None
    line = re.sub(r"\s+", " ", line).strip(" ,;:-–—|")
    if had_contact and len(re.sub(r"[\W\d_]", "", line)) < 15:
        return None
    if line != orig.strip():
        stats["lines_changed"] = stats.get("lines_changed", 0) + 1
    return line or None


# ---------------- Цэвэрлэх ----------------

BOILER = re.compile(
    r"^(?:гүйцэтгэх үндсэн үүрэг|ажлын байранд тавигдах шаардлага|тавигдах шаардлага|нэмэлт мэдээлэл|"
    r"шаардлагатай ур чадварууд?|хангамж урамшуулал|ажлын байрны зорилго|үндсэн үүрэг|шаардлага|"
    r"cv илгээх|нийцэл шалгах|ажлын зар|zangia\.?mn|давуу тал|боловсрол|туршлага|үүнд|боломж|ур чадвар|"
    r"бидний санал болгох зүйлс?|бид танд санал болгож байна|бидэнтэй нэгдсэнээр|"
    r"responsibilities|requirements|qualifications|additional information|benefits|job description)\s*:?$",
    re.I,
)
APPLY_BOILER = re.compile(r"zangia|cv[- ]?(?:гээ|ээ|ээр)?\s.*илгээ|анкет.*(?:бөглө|илгээ)|apply (?:via|through|on)", re.I)
BULLET = re.compile(r"^[\s•·●▪■◆◇○►▶➢➤✓✔☑\-–—*+>]+|^\(?\d{1,2}[.)]\s+|^[a-zа-я][.)]\s+")


def clean_lines(lines, stats):
    out = []
    for raw in lines:
        line = raw.replace("\u00a0", " ").replace("\u200b", "")
        line = re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F]", " ", line)  # emoji
        line = BULLET.sub("", line)
        line = re.sub(r"\s+", " ", line).strip()
        if not line or not re.search(r"[A-Za-zА-Яа-яӨөҮүЁё]", line):
            continue
        if BOILER.match(line):
            continue
        line = scrub(line, stats)
        if not line:
            continue
        if APPLY_BOILER.search(line) and len(line) < 160:
            stats["apply_line"] = stats.get("apply_line", 0) + 1
            continue
        out.append(line)
    return out


def split_sentences(text):
    # src/extract.py-тай ижил дүрэм
    out = []
    for line in text.splitlines():
        out += [s.strip() for s in re.split(r"(?<=[.!?;])\s+", line) if s.strip()]
    return out


def norm_key(text):
    return re.sub(r"\W+", "", text.lower())


def cmd_build():
    OUT.mkdir(parents=True, exist_ok=True)
    stats, seen, jobs = {}, set(), []
    branch_count = {}
    files = sorted((RAW / "job").glob("*.html"))
    for p in files:
        html = p.read_text(encoding="utf-8")
        j = parse_job(html)
        if not j:
            continue
        branch_count[j["branch_en"]] = branch_count.get(j["branch_en"], 0) + 1
        if not is_it(j["title"], j["branch_en"]):
            continue
        lines = []
        for part in ("description", "requirements", "additional"):
            lines += clean_lines(html_to_lines(j[part]), stats)
        if j["salary"]:
            lines.append(f"Цалин: {j['salary']}")
        if j["benefits"]:
            lines.append("Хангамж урамшуулал: " + ", ".join(j["benefits"]))
        text = "\n".join(lines)
        if len(text) < 80:
            stats["too_short"] = stats.get("too_short", 0) + 1
            continue
        # Давхардсан зар (ижил гарчиг+компани эсвэл ижил агуулга)
        k1 = (norm_key(j["title"]), norm_key(j["company"]))
        k2 = hashlib.md5(norm_key("\n".join(lines[:-2] if j["benefits"] else lines)).encode()).hexdigest()
        if k1 in seen or k2 in seen:
            stats["dup_posting"] = stats.get("dup_posting", 0) + 1
            continue
        seen.update([k1, k2])
        mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds")
        jobs.append({
            "id": f"zangia-{j['code']}",
            "url": f"{BASE}/job/{j['code']}",
            "title": j["title"],
            "company": j["company"],
            "category": j["branch_mn"] or j["branch_en"],
            "category_en": j["branch_en"],
            "skills": j["skills"],
            "text": text,
            "fetched_at": mtime,
        })

    seen_s = set()
    sents = []
    for job in jobs:
        for s in split_sentences(job["text"]):
            if s in seen_s or BOILER.match(s.rstrip(".!")):
                continue
            seen_s.add(s)
            sents.append({"source_id": job["id"], "text": s})

    with open(OUT / "jobs.jsonl", "w", encoding="utf-8") as f:
        for job in jobs:
            f.write(json.dumps(job, ensure_ascii=False) + "\n")
    with open(OUT / "job_sentences.jsonl", "w", encoding="utf-8") as f:
        for s in sents:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")

    cats = {}
    for job in jobs:
        cats[job["category"]] = cats.get(job["category"], 0) + 1
    print(f"уншсан зар: {len(files)}, IT зар: {len(jobs)}, өгүүлбэр: {len(sents)}")
    print("ангилал:", json.dumps(dict(sorted(cats.items(), key=lambda x: -x[1])), ensure_ascii=False))
    print("бүх салбар:", json.dumps(dict(sorted(branch_count.items(), key=lambda x: -x[1])), ensure_ascii=False))
    print("цэвэрлэгээ:", json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    {"fetch": cmd_fetch, "build": cmd_build}[sys.argv[1] if len(sys.argv) > 1 else "fetch"]()
