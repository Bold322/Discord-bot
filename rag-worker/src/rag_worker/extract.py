"""Файлаас цэвэр текст гаргаж авна: .txt, .md, .pdf, .docx."""

from __future__ import annotations

import io
import re
from collections import Counter
from collections.abc import Callable
from pathlib import PurePath


# Өгүүлбэрийн төгсгөл: цэг, асуултын тэмдэг гэх мэт, ард нь хаалт эсвэл хашилт байж болно.
_SENTENCE_END = re.compile(r"[.!?…:][\"'”’)\]]*$")


class ExtractError(RuntimeError):
    pass


def extract_text(data: bytes, file_name: str) -> str:
    """Файлын агуулгаас текст гаргана. Төрлийг өргөтгөлөөр нь тодорхойлно."""
    suffix = PurePath(file_name).suffix.lower()
    extractor = _EXTRACTORS.get(suffix)
    if extractor is None:
        supported = ", ".join(sorted(_EXTRACTORS))
        raise ExtractError(f"{suffix or file_name!r} төрлийг дэмжихгүй. Дэмжих төрлүүд: {supported}")

    text = extractor(data)
    if not text.strip():
        raise ExtractError(f"{file_name}: текст олдсонгүй (скан хийсэн зураг байж магадгүй)")
    return text


def _plain(data: bytes) -> str:
    return data.decode("utf-8-sig", errors="replace")


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = [page.extract_text() or "" for page in reader.pages]
    return _join_pages(_drop_repeated_lines(pages))


def _join_pages(pages: list[str]) -> str:
    """Хуудсуудыг нэг текст болгоно.

    Хуудас өгүүлбэрийн дунд дууссан бол дараагийн хуудастай шууд залгана: тэгэхгүй бол
    хуудасны зааг дээр өгүүлбэр хоёр догол мөр болж тасарна.
    """
    text = ""
    for page in (page.strip() for page in pages):
        if not page:
            continue
        if text:
            text += "\n\n" if _SENTENCE_END.search(text) else "\n"
        text += page
    return text


def _drop_repeated_lines(pages: list[str]) -> list[str]:
    """Хуудасны талаас илүүд давтагддаг мөрүүдийг хасна: header, footer, хуудасны дугаар.

    Эдгээр нь агуулга биш бөгөөд хуудасны зааг дээр өгүүлбэрийн дундуур орж chunk-ийг бохирдуулдаг.
    Тоог нь үл тооцож харьцуулна: "Хуудас 1", "Хуудас 2" ижил мөр гэж тооцогдоно.
    """
    if len(pages) < 3:
        return pages

    def key(line: str) -> str:
        return re.sub(r"\d+", "#", line.strip())

    counts = Counter(k for page in pages for k in {key(line) for line in page.splitlines()} if k)
    repeated = {k for k, count in counts.items() if count > len(pages) / 2}
    return ["\n".join(line for line in page.splitlines() if key(line) not in repeated) for page in pages]


def _docx(data: bytes) -> str:
    from docx import Document
    from docx.table import Table

    blocks: list[str] = []
    for block in Document(io.BytesIO(data)).iter_inner_content():
        if isinstance(block, Table):
            rows = (" | ".join(cell.text.strip() for cell in row.cells) for row in block.rows)
            blocks.append("\n".join(rows))
            continue
        text = block.text.strip()
        if not text:
            continue
        # Word-ийн гарчгийн хэв маягийг Markdown гарчиг болгоно: chunker хэсгийн хилийг таньдаг.
        heading = re.fullmatch(r"Heading (\d)", block.style.name or "")
        blocks.append(f"{'#' * int(heading.group(1))} {text}" if heading else text)
    return "\n\n".join(blocks)


_EXTRACTORS: dict[str, Callable[[bytes], str]] = {
    ".txt": _plain,
    ".md": _plain,
    ".markdown": _plain,
    ".pdf": _pdf,
    ".docx": _docx,
}

SUPPORTED_SUFFIXES = frozenset(_EXTRACTORS)
