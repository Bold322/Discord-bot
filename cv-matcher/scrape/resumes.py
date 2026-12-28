"""Нээлттэй лицензтэй, нэргүйжүүлсэн CV датасетуудыг (LiveCareer резюме, SkillSpan) татаж, IT/tech резюмег цэвэрлэн өгүүлбэр болгож, skill span label-ийг манай форматад хөрвүүлж хадгална."""

import csv
import html
import json
import re
import sys
import urllib.request
import zipfile
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "resumes"
OUT = ROOT / "data" / "real"

HF = "https://huggingface.co/datasets/{repo}/resolve/main/{path}"

# --- Татах датасетууд (лиценз нь ML/судалгаанд ашиглахыг зөвшөөрдөг) ---
LIVECAREER = {
    "repo": "opensporks/resumes",
    "files": ["Resume/Resume.csv"],
    "license": "CC0-1.0",
}
SKILLSPAN = {
    "repo": "jjzha/skillspan",
    "files": ["train.json", "dev.json", "test.json"],
    "license": "CC-BY-4.0",
}


def download(ds):
    """Файл бүрийг data/raw/resumes/<нэр>/ руу татна (байвал алгасна)."""
    folder = RAW / ds["repo"].replace("/", "__")
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for f in ds["files"]:
        dst = folder / Path(f).name
        if not dst.exists() or dst.stat().st_size == 0:
            print(f"татаж байна: {ds['repo']}/{f}")
            req = urllib.request.Request(HF.format(repo=ds["repo"], path=f), headers={"User-Agent": "cv-matcher-research"})
            with urllib.request.urlopen(req) as r, open(dst, "wb") as w:
                w.write(r.read())
        paths.append(dst)
    return paths


# --- HTML -> мөр бүхий текст ---
BLOCK_TAGS = {"div", "p", "li", "br", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "section"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(h):
    p = _Text()
    p.feed(h)
    return html.unescape("".join(p.parts))


# --- PII (хувийн мэдээлэл) устгах regex ---
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|org|edu|gov|mil)(?:/\S*)?\b", re.I)
PROFILE = re.compile(r"\b(?:linkedin|github|beknown|facebook|twitter|instagram)\.com/\S*", re.I)
PHONE = re.compile(r"(?:\+\d{1,3}[\s.-]?)?\(?\b\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
HONORIFIC = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr|Prof)\.?\s+[A-Z][a-z]+(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-z]+)?")  # Mr. Hale гэх мэт хүний нэр
LEFTOVER = re.compile(r"\bwww\.(?=\s|$)|\b(?:LinkedIn|GitHub)\s*:\s*(?=\n|$)", re.I)
# LiveCareer-ийн орлуулагч (нэргүйжүүлсэн хэсэг)
PLACEHOLDER = re.compile(r"\bCompany Name\b|\bCity\s*,\s*State\b|－")
NAME_TOKEN = re.compile(r"[A-Za-z]{3,}")


def name_pairs(text):
    """И-мэйл / профайл URL-аас нэр (жишээ нь kelly-simard) олж, текстээс хайх bigram болгоно."""
    pairs = set()
    for m in list(EMAIL.finditer(text)) + list(PROFILE.finditer(text)):
        s = m.group(0)
        s = s.split("@")[0] if "@" in s else s.split("/", 2)[-1]
        toks = [t.lower() for t in NAME_TOKEN.findall(s)]
        for a, b in zip(toks, toks[1:]):
            pairs.add((a, b))
    return pairs


def scrub(text):
    """И-мэйл, утас, URL, профайлын линк, тэдгээрээс олдсон нэрийг арилгана."""
    for a, b in name_pairs(text):
        text = re.sub(rf"\b{a}\W{{1,3}}{b}\b", " ", text, flags=re.I)
    for rx in (PROFILE, EMAIL, URL, SSN, PHONE, HONORIFIC, LEFTOVER):
        text = rx.sub(" ", text)
    return text


def normalize(text):
    """Bullet, багана хоорондын олон зай, цэгэн шугамыг мөр болгож, зайг нэгтгэнэ."""
    text = text.replace("\r", "\n").replace("\xa0", " ")
    text = PLACEHOLDER.sub(" ", text)
    text = re.sub(r"\.{4,}|_{3,}|-{4,}|={3,}", " ", text)  # цэгэн/зураасан шугам
    text = re.sub(r"\s*[·•●▪■◦❖➢►✓*]\s+", "\n", text)  # bullet -> шинэ мөр
    text = re.sub(r"[ \t]{3,}", "\n", text)  # багана хоорондын зай -> шинэ мөр
    lines = []
    for ln in text.split("\n"):
        ln = re.sub(r"\s+", " ", ln).strip(" ,;:-|")
        ln = re.sub(r"\s+([,.;:!?)])", r"\1", ln)
        # үсэггүй мөр, огнооны үлдэгдэл ("to", "Current") мөрийг хаяна
        if re.search(r"[A-Za-z]", ln) and not re.fullmatch(r"(?i)(?:to|current|present|to (?:current|present))", ln):
            lines.append(ln)
    return "\n".join(lines)


# --- IT/tech шүүлтүүр ---
TECH_CATS = {"INFORMATION-TECHNOLOGY": 1, "DESIGNER": 2, "DIGITAL-MEDIA": 2}  # ангилал: шаардлагатай түлхүүр үгийн тоо
OTHER_MIN = 4  # бусад ангилалд (ENGINEERING гэх мэт) шаардах "хүчтэй" tech түлхүүр үгийн тоо
TECH_KW = [
    "software", "developer", "programming", "python", "java", "javascript", "typescript", "c#", "c++", ".net", "php",
    "ruby", "golang", "kotlin", "swift", "sql", "mysql", "postgresql", "oracle", "mongodb", "nosql", "html", "css",
    "react", "angular", "node.js", "django", "spring", "linux", "unix", "windows server", "active directory", "vmware",
    "aws", "azure", "cloud", "docker", "kubernetes", "jenkins", "git", "devops", "api", "database", "network",
    "tcp/ip", "cisco", "firewall", "cybersecurity", "help desk", "sharepoint", "sap", "salesforce", "tableau",
    "power bi", "machine learning", "data analysis", "etl", "hadoop", "spark", "agile", "scrum", "jira", "qa",
    "selenium", "photoshop", "illustrator", "indesign", "after effects", "figma", "sketch", "ux", "ui design",
    "web design", "wordpress", "seo", "autocad", "matlab", "excel", "vba", "visual basic", "shell", "powershell",
]
# Олон мэргэжилд таардаг ерөнхий үгс — бусад ангилалд тоолохгүй
GENERIC_KW = {
    "software", "developer", "programming", "network", "cloud", "api", "database", "excel", "agile", "scrum", "qa",
    "sap", "help desk", "seo", "sharepoint", "salesforce", "tableau", "power bi", "autocad", "matlab", "jira",
    "oracle", "data analysis", "web design", "ui design", "photoshop", "illustrator", "indesign", "wordpress", "shell",
    "windows server", "active directory", "vba", "visual basic", "etl", "cisco", "firewall", "ux",
}
KW_RX = {k: re.compile(r"(?<![\w.+#])" + re.escape(k) + r"(?![\w+#])", re.I) for k in TECH_KW}


def tech_score(text, strong_only=False):
    return sum(1 for k, rx in KW_RX.items() if not (strong_only and k in GENERIC_KW) and rx.search(text))


SENT_SPLIT = re.compile(r"(?<=[.!?;])\s+")


def sentences(text):
    """Эхлээд мөрөөр, дараа нь [.!?;]-ийн араас хуваана."""
    for ln in text.split("\n"):
        for s in SENT_SPLIT.split(ln):
            s = s.strip()
            if len(s) >= 2 and re.search(r"[A-Za-z]", s):
                yield s


NAMES = {
    "repo": "nltk/nltk_data (names corpus, Kantrowitz)",
    "url": "https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/corpora/names.zip",
}
# Хувийн мэдээллийн мөр (паспорт, төрсөн огноо, гэр бүлийн байдал г.м.)
PERSONAL_LINE = re.compile(
    r"(?i)passport|date of birth|\bd\.?o\.?b\b|marital|father'?s|mother'?s|nationality|visa (?:status|details)"
    r"|permanent address|\bgender\b|religion|\bsex\s*:|\bage\s*:"
)
TITLE_BIGRAM = re.compile(r"\b([A-Z][a-z]+)\s+([A-Z][a-z'-]+)\b")
INITIAL_SURNAME = re.compile(r"\b[A-Z]\.\s?([A-Z][a-z]{2,})\b")
FIRST_INITIAL = re.compile(r"\b([A-Z][a-z]+)\s+[A-Z]\.(?=\s|,|$)")
WORD = re.compile(r"[A-Za-z][A-Za-z'-]+")


def load_first_names():
    """Нэр илрүүлэхэд ашиглах англи нэрсийн жагсаалт (зөвхөн шүүлтүүрт, дахин түгээхгүй)."""
    folder = RAW / "_names"
    folder.mkdir(parents=True, exist_ok=True)
    z = folder / "names.zip"
    if not z.exists():
        print("татаж байна: nltk names corpus")
        urllib.request.urlretrieve(NAMES["url"], z)
    with zipfile.ZipFile(z) as zf:
        return {
            ln.strip().lower()
            for f in ("names/male.txt", "names/female.txt")
            for ln in zf.read(f).decode("latin-1").splitlines()
            if ln.strip() and not ln.startswith("#")
        }


class NameFilter:
    """Ховор (1-2 резюмед л гардаг) том үсэгтэй үгсээс хүний нэр шиг мөрийг илрүүлнэ."""

    def __init__(self, texts, first_names):
        self.first = first_names
        self.df, self.lower = Counter(), Counter()
        for t in texts:
            words = WORD.findall(t)
            self.df.update({w.lower() for w in words})
            self.lower.update(w for w in words if w.islower())

    def rare(self, w):
        w = w.lower()
        return self.df[w] <= 2 and self.lower[w] < 2 and not tech_score(w)

    def has_name(self, line):
        for a, b in TITLE_BIGRAM.findall(line):
            if (a.lower() in self.first and self.rare(b)) or (self.rare(a) and self.rare(b)):
                return True
        if any(self.rare(sn) for sn in INITIAL_SURNAME.findall(line)):
            return True
        # Нийтлэлийн зохиогчийн жагсаалтын хэсэг: "Eaton: Introduction to ..."
        m = re.match(r"([A-Z][a-z]+):", line)
        if m and self.lower[m.group(1).lower()] < 2 and not tech_score(m.group(1)):
            return True
        return any(a.lower() in self.first for a in FIRST_INITIAL.findall(line))


def build_resumes():
    (csv_path,) = download(LIVECAREER)
    csv.field_size_limit(sys.maxsize)
    rows = list(csv.DictReader(open(csv_path, encoding="utf-8", newline="")))
    texts = [normalize(scrub(html_to_text(r["Resume_html"]))) for r in rows]
    names = NameFilter(texts, load_first_names())
    kept, dropped_lines = [], []
    for r, text in zip(rows, texts):
        cat = r["Category"].strip()
        score = tech_score(text, strong_only=cat not in TECH_CATS)
        need = TECH_CATS.get(cat, OTHER_MIN)
        if score < need or len(text) < 300:
            continue
        # Нэр, хувийн мэдээлэлтэй мөрийг бүхэлд нь хаяна; эхний мөр (албан тушаал) том үсгээр биш бол нэр байж болзошгүй
        lines = []
        for i, ln in enumerate(text.split("\n")):
            if (i == 0 and not ln.isupper()) or PERSONAL_LINE.search(ln) or names.has_name(ln):
                dropped_lines.append(ln)
            else:
                lines.append(ln)
        text = "\n".join(lines)
        # Үлдсэн PII байгаа эсэхийг дахин шалгана
        assert not EMAIL.search(text) and not PHONE.search(text) and not PROFILE.search(text), r["ID"]
        kept.append({
            "id": f"livecareer-{r['ID']}",
            "source_dataset": LIVECAREER["repo"],
            "license": LIVECAREER["license"],
            "category": cat.lower(),
            "text": text,
        })
    print(f"LiveCareer: нийт {len(rows)}, IT/tech шүүлтүүрээр үлдсэн {len(kept)}, нэр/PII-тэй {len(dropped_lines)} мөр хассан")
    if "-v" in sys.argv:
        for ln in dropped_lines:
            print("   [хассан]", ln[:120])
    return kept


def detok(tokens):
    """SkillSpan-ий токенуудыг текст болгож, токен бүрийн (start, end)-ийг буцаана."""
    text, offs = "", []
    no_space_before = {",", ".", ";", ":", "!", "?", ")", "]", "%", "'s", "n't"}
    for i, t in enumerate(tokens):
        if i > 0 and t not in no_space_before and tokens[i - 1] not in {"(", "["}:
            text += " "
        offs.append((len(text), len(text) + len(t)))
        text += t
    return text, offs


def build_skillspan():
    """SkillSpan-ий 'knowledge' (технологи/хэрэгсэл/хэл) BIO label-ийг char span болгоно."""
    out, seen, dropped = [], set(), 0
    for p in download(SKILLSPAN):
        for line in open(p, encoding="utf-8"):
            r = json.loads(line)
            toks, tags = r["tokens"], r["tags_knowledge"]
            # <ORGANIZATION> гэх мэт нэргүйжүүлсэн орлуулагчтай, эсвэл хэт богино өгүүлбэрийг хаяна
            if len(toks) < 3 or any(re.fullmatch(r"<[A-Z_]+>", t) for t in toks):
                dropped += 1
                continue
            text, offs = detok(toks)
            if EMAIL.search(text) or URL.search(text):
                dropped += 1
                continue
            spans, cur = [], None
            for (s, e), g in zip(offs, tags):
                if g == "B":
                    if cur:
                        spans.append(cur)
                    cur = [s, e]
                elif g == "I" and cur:
                    cur[1] = e
                else:
                    if cur:
                        spans.append(cur)
                    cur = None
            if cur:
                spans.append(cur)
            if text in seen:
                continue
            seen.add(text)
            out.append({"text": text, "spans": spans, "split": p.stem})  # train / dev / test-ийг хадгална
    print(f"SkillSpan: {len(out)} өгүүлбэр (span-тай {sum(1 for o in out if o['spans'])}), хассан {dropped}")
    return out


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def main():
    resumes = build_resumes()
    write_jsonl(OUT / "resumes.jsonl", resumes)

    # Өгүүлбэрт хувааж, давхардлыг арилгана
    sents, seen = [], set()
    for r in resumes:
        for s in sentences(r["text"]):
            key = s.lower()
            if key not in seen:
                seen.add(key)
                sents.append({"source_id": r["id"], "text": s})
    write_jsonl(OUT / "resume_sentences.jsonl", sents)
    print(f"resume_sentences: {len(sents)} давхардалгүй өгүүлбэр")

    labeled = build_skillspan()
    write_jsonl(OUT / "skillspan_labeled.jsonl", labeled)

    # Хөрвүүлэлтийг шалгах: text[start:end]-ийг хэвлэнэ
    shown = 0
    for o in labeled:
        if len(o["spans"]) >= 2:
            print("  ", o["text"][:110], "->", [o["text"][s:e] for s, e in o["spans"]])
            shown += 1
            if shown == 5:
                break


if __name__ == "__main__":
    main()
