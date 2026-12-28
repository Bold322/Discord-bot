"""Synthetic CV/ажлын зарын өгүүлбэрийг хэсгүүдээс (угтвар + skill жагсаалт + төгсгөл) нийлүүлж үүсгээд, skill бүрийн char span label-ийг хамт хадгална."""

import json
import random
import re
from pathlib import Path

from skills import SKILLS, TRAIN_SKILLS, HELDOUT_SKILLS

random.seed(42)

# --- Өгүүлбэрийн хэсгүүд. Жагсаалт бүрийг train / val / test гэж 3 хуваана (split()-ийг харна) ---

MN_PREFIX = [
    "{N} жил", "Сүүлийн {N} жилд", "Өмнөх ажил дээрээ", "Төсөлдөө", "Их сургуульд байхдаа",
    "Одоогийн ажилдаа", "Хувийн төсөл дээрээ", "Компанидаа", "Багтайгаа хамт", "Дадлага хийхдээ",
    "Чөлөөт цагаараа", "Сүүлийн төсөлдөө", "Стартап дээрээ", "Фриланс ажилдаа",
]
MN_CV_TAIL = [
    " ашиглан систем хөгжүүлсэн.", " дээр backend бичсэн.", "-ийг өдөр тутам ашигладаг.",
    " хэлээр программ бичсэн.", " ашиглан вэб апп хийсэн.", " дээр сертификаттай.",
    "-ийг нэвтрүүлсэн.", " ашиглан {N} жил ажилласан.", "-тэй ажиллаж байсан.",
    " дээр микросервис бүтээсэн.", " ашиглаж dashboard хийсэн.", "-ийг бие даан сурсан.",
    " технологиор {N} жилийн туршлагатай.", " дээр төсөл удирдсан.", "-ийн тусламжтай data pipeline хийсэн.",
    " ашиглан mobile апп гаргасан.", " дээр ажиллах дуртай.", " ашиглаж автоматжуулалт хийсэн.",
    " дээр нээлттэй эхийн төсөлд хувь нэмэр оруулсан.", " ашиглан тайлан бэлтгэдэг.", "-ийг сайн эзэмшсэн.",
]
MN_JOB_TAIL = [
    " дээр {N}+ жилийн туршлагатай байх.", "-ийг сайн мэддэг байх.", " мэддэг бол давуу тал болно.",
    " ашиглаж байсан туршлагатай байх.", "-тэй ажиллаж байсан бол давуу тал.",
    " хэлээр минимум {N} жил ажилласан байх.", " технологиудыг эзэмшсэн байх.",
    " дээр ажиллах чадвартай байх.", "-ийн талаар гүнзгий мэдлэгтэй байх.",
    " ашиглан систем зохион байгуулж чаддаг байх.", " мэддэг байх шаардлагатай.",
    "-ийг ойлгодог байх.", " дээр {N}-аас дээш жил ажилласан байх.", " мэдлэгтэй бол давуу тал.",
    " ашигладаг багт нэгдэх.",
]
EN_PREFIX = [
    "Experienced in ", "Proficient in ", "Built microservices using ", "Migrated the legacy system to ",
    "{N} years of experience with ", "Worked with ", "Developed dashboards with ", "Familiar with ",
    "Designed data pipelines on ", "Strong knowledge of ", "Must have {N}+ years of ", "Experience with ",
    "Hands-on experience with ", "Knowledge of ", "Deployed services on ", "Wrote tests for ",
    "Led the adoption of ", "Comfortable working with ", "Solid understanding of ", "Expert in ",
    "Previously used ", "Contributed to projects using ", "Implemented features in ", "Good command of ",
    "Background in ",
]
EN_SUFFIX = [
    ".", " is a plus.", " is required.", " for {N} years.", " in production.", " at scale.",
    " preferred.", " (nice to have).", " daily.", " on a large team.", " for internal tools.",
    " in a startup environment.", " with a focus on performance.", " across several projects.",
]
HEADERS = [
    "Ур чадвар: ", "Skills: ", "Технологи: ", "Шаардлага: ", "Requirements: ", "Tech stack: ",
    "Nice to have: ", "Preferred: ", "• ", "- ", "Хэрэглэдэг хэрэгсэл: ", "Tools: ", "Давуу тал: ",
    "Core skills: ",
]
DISTRACTORS = [
    "Багаар ажиллах чадвартай.", "Хариуцлагатай, цаг баримталдаг.",
    "Улаанбаатар хотод байрлах оффист ажиллана.", "Цалин тохиролцоно.",
    "Англи хэлний дундаас дээш түвшин.", "Strong communication skills.",
    "Bachelor's degree in Computer Science.", "МУИС-ийг Компьютерийн ухааны чиглэлээр төгссөн.",
    "Ажлын цаг 09:00-18:00.", "Монгол хэлээр чөлөөтэй харилцдаг.", "Shift-ийн хуваарьтай ажиллана.",
    "Excellent problem-solving abilities.", "Өөрийгөө хөгжүүлэх хүсэлтэй.", "Remote work available.",
    "Нийгмийн даатгал, эрүүл мэндийн даатгалтай.", "Senior Developer at Unitel.",
    "Worked at Golomt Bank for 3 years.", "Хаан Банкинд 2 жил ажилласан.", "Team Lead албан тушаалтай.",
    "Responsible for Mobile Team.", "Product Manager-тэй хамтран ажилласан.",
    "Flexible working hours.", "Жилд 2 удаа урамшуулал олгоно.", "Дотуур байрны хөнгөлөлттэй.",
]
# {F} = зохиомол ЖИНХЭНЭ НЭР (компани, хүн), skill БИШ. "Танихгүй үг = skill" гэсэн буруу дүрэм сурахаас сэргийлнэ.
FAKE_ENTITY = [
    "{F} ХХК-д {N} жил ажилласан.", "Worked at {F} for {N} years.", "{F} Bank-д дадлага хийсэн.",
    "Team Lead at {F}.", "Тодорхойлолт: {F} компанийн захирал.", "{F} төслийн ахлагч байсан.",
    "Client: {F} Group.", "{F} Academy-г төгссөн.", "Intern at {F} Labs.", "{F} хотод амьдардаг.",
    "Manager: {F}.", "{F} Systems-т ажилд орсон.",
]


TITLE_LEVEL = ["", "", "Junior ", "Senior ", "Lead ", "Middle ", "Ахлах ", "Principal ", "Head of "]
TITLE_AREA = ["Backend ", "Frontend ", "Full-stack ", "Platform ", "Data ", "Mobile ", "DevOps ", "Cloud ",
              "QA ", "Security ", "Software ", "UI/UX ", "Machine Learning ", ""]
TITLE_ROLE = ["Developer", "Engineer", "Analyst", "Designer", "Architect", "Хөгжүүлэгч", "Инженер",
              "Программист", "Мэргэжилтэн", "Manager"]


def title_line():
    """Албан тушаалын мөр ("Senior Backend Developer"). Энэ нь skill биш тул бүхэлдээ O tag авна."""
    t = random.choice(TITLE_LEVEL) + random.choice(TITLE_AREA) + random.choice(TITLE_ROLE)
    return random.choice([t, t, f"{fake_name(False)} — {t}", f"{t} ({random.choice(['Remote', 'Full-time', 'Бүтэн цаг'])})"])


def split(items):
    """Жагсаалтыг 7-д 5 / 1 / 1 харьцаагаар train / val / test болгон хуваана."""
    return {
        "train": [x for i, x in enumerate(items) if i % 7 < 5],
        "val": [x for i, x in enumerate(items) if i % 7 == 5],
        "test": [x for i, x in enumerate(items) if i % 7 == 6],
    }


PARTS = {name: split(items) for name, items in {
    "mn_prefix": MN_PREFIX, "mn_cv": MN_CV_TAIL, "mn_job": MN_JOB_TAIL, "en_prefix": EN_PREFIX,
    "en_suffix": EN_SUFFIX, "headers": HEADERS, "distractors": DISTRACTORS, "fake_entity": FAKE_ENTITY,
}.items()}

SYLLABLES = ["zen", "tra", "vex", "kor", "lum", "qui", "bra", "nix", "dor", "fal", "mo", "rik", "sta", "vo", "gel", "pra"]
SUFFIXES = ["", "", "", ".js", "DB", " Cloud", "SQL", " Studio", "++", "Script", " API", ".io"]


def fake_name(with_suffix=True):
    name = "".join(random.choice(SYLLABLES) for _ in range(random.randint(2, 3)))
    name = random.choice([name.capitalize(), name.capitalize(), name.upper()[:4], name])
    return name + (random.choice(SUFFIXES) if with_suffix else "")


def surface(skill):
    if skill not in SKILLS:
        return skill
    f = random.choice([skill] + SKILLS[skill])
    r = random.random()
    if r < 0.15:
        f = f.lower()
    elif r < 0.25 and len(f) <= 5:
        f = f.upper()
    return f


class Builder:
    """Текстийг хэсэг хэсгээр нь угсарч, skill-ийн char span-ийг тэмдэглэнэ."""

    def __init__(self):
        self.text, self.spans = "", []

    def add(self, s):
        self.text += re.sub(r"\{N\}", lambda _: str(random.randint(1, 10)), s)

    def add_skill(self, s):
        self.spans.append((len(self.text), len(self.text) + len(s)))
        self.text += s


class Pool:
    """Skill slot бүрийг fake_ratio магадлалтайгаар зохиомол нэрээр, бусдыг жинхэнэ skill-ээр дүүргэнэ."""

    def __init__(self, real, fake_ratio):
        self.real, self.fake_ratio = real, fake_ratio

    def sample(self, k):
        return [fake_name() if random.random() < self.fake_ratio else surface(r)
                for r in random.sample(self.real, k)]


def add_skill_list(b, skills, joiners):
    for i, s in enumerate(skills):
        if i:
            b.add(random.choice(joiners) if i < len(skills) - 1 else random.choice(joiners[-2:]))
        b.add_skill(s)


def sentence(b, P, pool):
    kind = random.choices(["mn_cv", "mn_job", "en", "header", "distract", "entity", "title"],
                          [3, 3, 3, 2, 1.5, 1.5, 1])[0]
    if kind == "title":
        b.add(title_line())
        return
    if kind in ("mn_cv", "mn_job"):
        if random.random() < 0.4:
            b.add(random.choice(P["mn_prefix"]) + " ")
        add_skill_list(b, pool.sample(random.randint(1, 3)), [", ", ", ", " болон ", " ба "])
        b.add(random.choice(P[kind]))
    elif kind == "en":
        b.add(random.choice(P["en_prefix"]))
        add_skill_list(b, pool.sample(random.randint(1, 3)), [", ", ", ", " and ", " & "])
        b.add(random.choice(P["en_suffix"]))
    elif kind == "header":
        b.add(random.choice(P["headers"]))
        joiner = random.choice([", ", " / ", " | ", ", "])
        for i, s in enumerate(pool.sample(random.randint(1, 5))):
            if i:
                b.add(joiner)
            b.add_skill(s)
            if random.random() < 0.2:
                b.add(random.choice([" ({N} жил)", " - {N} жил", " ({N}+ years)"]))
    elif kind == "distract":
        b.add(random.choice(P["distractors"]))
    else:
        b.add(random.choice(P["fake_entity"]).replace("{F}", fake_name(with_suffix=False)))


def make_sample(P, pool):
    b = Builder()
    for j in range(random.randint(1, 3)):
        if j:
            b.add(random.choice([" ", "\n"]))
        sentence(b, P, pool)
    return {"text": b.text, "spans": b.spans}


def write(path, n, split_name, pool):
    P = {name: parts[split_name] for name, parts in PARTS.items()}
    with open(path, "w", encoding="utf-8") as f:
        for _ in range(n):
            f.write(json.dumps(make_sample(P, pool), ensure_ascii=False) + "\n")


if __name__ == "__main__":
    Path("data").mkdir(exist_ok=True)
    write("data/train.jsonl", 30000, "train", Pool(TRAIN_SKILLS, fake_ratio=0.5))
    # val: хараагүй хэсгүүд + зохиомол нэр. Checkpoint-ийг цээжлэлтээр бус ерөнхийлөх чадвараар нь сонгоно.
    write("data/val.jsonl", 2000, "val", Pool(TRAIN_SKILLS, fake_ratio=1.0))
    # test: хараагүй хэсгүүд + хараагүй ЖИНХЭНЭ skill. Эцэст нь зөвхөн нэг удаа харна.
    write("data/test_unseen.jsonl", 2000, "test", Pool(HELDOUT_SKILLS, fake_ratio=0.0))

    with open("data/train.jsonl", encoding="utf-8") as f, open("data/corpus.txt", "w", encoding="utf-8") as out:
        for line in f:
            out.write(json.loads(line)["text"] + "\n")

    for _ in range(3):
        print(json.loads(open("data/train.jsonl", encoding="utf-8").readlines()[random.randint(0, 999)])["text"])
    print("\ntrain 30000 | val 2000 | test_unseen 2000")
