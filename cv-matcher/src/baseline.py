"""Rule-based baseline: зөвхөн мэддэг skill-ийнхээ жагсаалтаар хайна. Model үүнээс илүү байх ёстой."""

import re

from skills import SKILLS


def build_patterns(skill_names):
    forms = set()
    for s in skill_names:
        forms.add(s)
        forms.update(SKILLS[s])
    forms = sorted(forms, key=len, reverse=True)  # урт нэрийг түрүүлж ("spring boot" > "spring")
    return [re.compile(rf"(?<![\w.+#]){re.escape(f)}(?![\w+#]|\.\w)", re.IGNORECASE) for f in forms]


def dict_extract(text, patterns):
    taken, spans = [False] * len(text), []
    for p in patterns:
        for m in p.finditer(text):
            if not any(taken[m.start():m.end()]):
                spans.append((m.start(), m.end()))
                for i in range(m.start(), m.end()):
                    taken[i] = True
    return sorted(spans)
