"""Текстийг embedding-д тохирсон хэмжээтэй хэсгүүдэд (chunk) хуваана.

Арга нь хоёр алхамтай:
1. Текстийг бүтцээр нь дээрээс доош задална: догол мөр → өгүүлбэр → мөр → үг → тэмдэгт.
   Хэсэг chunk_size-д багтаж байвал цааш задлахгүй. Өгүүлбэр мөрөөс түрүүлж байгаа нь
   PDF-ийн текст мөр бүрээр таслагдсан байдагтай холбоотой: chunk мөрийн биш, өгүүлбэрийн
   төгсгөлд хуваагдана.
2. Задалсан хэсгүүдийг chunk_size хүртэл дарааллаар нь нийлүүлнэ. Зэргэлдээ chunk-ууд
   chunk_overlap тэмдэгтээр давхцана: хилийн орчмын утга хоёр chunk-д хоёуланд нь үлдэнэ.

Markdown гарчиг (`# ...`) нь хэсгийн хил гэж тооцогдоно: гарчиг өөрийн тексттэйгээ нэг chunk-д
үлдэнэ, гарчгаар эхэлсэн chunk өмнөх хэсгээс давхцал авахгүй.

Хэмжээг token-оор биш тэмдэгтээр тоолно.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass

# Задлах түвшнүүд, томоос жижиг рүү. Тусгаарлагч нь өмнөх хэсгийнхээ төгсгөлд үлдэнэ.
_LEVELS = (
    re.compile(r"(\n{2,})"),  # догол мөр
    re.compile(r"((?<=[.!?…])\s+)"),  # өгүүлбэр
    re.compile(r"(\n)"),  # мөр
    re.compile(r"(\s+)"),  # үг
)
_HEADING = re.compile(r"#{1,6} ")  # Markdown гарчиг


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str


def normalize(text: str) -> str:
    """Мөрийн төгсгөлийг нэг хэлбэрт оруулж, илүүдэл хоосон мөрийг цэвэрлэнэ."""
    # Postgres-ийн TEXT багана NUL тэмдэгт хадгалдаггүй.
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_text(text: str, *, chunk_size: int = 1200, chunk_overlap: int = 200) -> list[Chunk]:
    """Текстийг chunk_size тэмдэгтээс урт биш chunk-уудад хуваана."""
    if chunk_size <= 0:
        raise ValueError("chunk_size эерэг тоо байх ёстой")
    if not 0 <= chunk_overlap < chunk_size:
        raise ValueError("chunk_overlap нь 0-ээс багагүй, chunk_size-аас бага байх ёстой")

    text = normalize(text)
    if not text:
        return []

    queue = deque(_split(text, chunk_size))
    chunks: list[str] = []
    current: list[str] = []  # одоо бүрдүүлж буй chunk-ийн хэсгүүд
    size = 0
    trailing_headings = 0  # current-ийн төгсгөлд дараалан байгаа гарчгийн тоо
    previous = None

    while queue:
        atom = queue[0]
        heading = (previous is None or previous.endswith("\n")) and bool(_HEADING.match(atom))
        overflow = size + len(atom) > chunk_size

        if current and overflow and size < chunk_size // 4:
            # Одоогийн chunk хэт жижиг (жишээ нь зөвхөн гарчиг): хаахын оронд дараагийн
            # хэсгийг задалж үлдсэн зайг дүүргэнэ. Гарчиг ганцаараа chunk болохгүй.
            queue.popleft()
            queue.extendleft(reversed(_split(atom, chunk_size - size)))
            continue

        # Chunk хагасаас илүү дүүрсэн үед гарчиг таарвал тэндээс шинэ chunk эхлүүлнэ.
        if current and (overflow or (heading and size >= chunk_size // 2)):
            # Төгсгөлд үлдсэн гарчгийг дараагийн chunk руу шилжүүлнэ: гарчиг текстээсээ салахгүй.
            keep = len(current) - (trailing_headings if trailing_headings < len(current) else 0)
            chunks.append("".join(current[:keep]))
            carried = current[keep:]
            if carried or heading:
                # Шинэ хэсэг эхэлж байгаа тул өмнөх хэсгээс давхцал авахгүй.
                current, size = carried, sum(map(len, carried))
            else:
                current, size = _overlap_tail(current, chunk_overlap, room=chunk_size - len(atom))
            trailing_headings = len(carried)
            continue  # энэ хэсгийг шинэ chunk-тэй дахин харьцуулна

        queue.popleft()
        current.append(atom)
        size += len(atom)
        trailing_headings = trailing_headings + 1 if heading and "\n" not in atom.strip() else 0
        previous = atom

    chunks.append("".join(current))
    texts = (chunk.strip() for chunk in chunks)
    return [Chunk(index, text) for index, text in enumerate(t for t in texts if t)]


def _split(text: str, max_len: int, level: int = 0) -> list[str]:
    """Текстийг max_len-ээс урт биш хэсгүүдэд хуваана. Хэсгүүдийг залгавал эх текст гарна."""
    if len(text) <= max_len:
        return [text]
    if level == len(_LEVELS):
        # Хоосон зайгүй маш урт мөр (жишээ нь урт URL): тэмдэгтээр нь тасална.
        return [text[i : i + max_len] for i in range(0, len(text), max_len)]

    parts = _LEVELS[level].split(text)  # [текст, тусгаарлагч, текст, тусгаарлагч, ...]
    pieces = (parts[i] + (parts[i + 1] if i + 1 < len(parts) else "") for i in range(0, len(parts), 2))
    return [atom for piece in pieces if piece for atom in _split(piece, max_len, level + 1)]


def _overlap_tail(parts: list[str], overlap: int, *, room: int) -> tuple[list[str], int]:
    """Дууссан chunk-ийн төгсгөлөөс дараагийн chunk-ийн эхэнд давтагдах хэсгийг авна.

    room нь дараагийн хэсгийг багтаахын тулд үлдээх ёстой зай: давхцал бүтнээрээ
    багтахгүй бол давхцалгүй үргэлжлүүлнэ.
    """
    if overlap == 0 or room < overlap:
        return [], 0

    tail: list[str] = []
    size = 0
    for part in reversed(parts):
        if size + len(part) > overlap:
            if not tail:
                # Сүүлийн хэсэг дангаараа overlap-аас урт: зөвхөн төгсгөлийг нь авна.
                for sub in reversed(_split(part, overlap)):
                    if size + len(sub) > overlap:
                        break
                    tail.insert(0, sub)
                    size += len(sub)
            break
        tail.insert(0, part)
        size += len(part)
    return tail, size
