import io

import pytest
from docx import Document

from rag_worker.extract import ExtractError, _drop_repeated_lines, _join_pages, extract_text


def test_plain_text_strips_bom():
    data = "﻿Сайн байна уу".encode("utf-8")
    assert extract_text(data, "note.txt") == "Сайн байна уу"


def test_markdown_is_read_as_is():
    assert extract_text("# Гарчиг\n\nТекст".encode(), "README.MD") == "# Гарчиг\n\nТекст"


def test_docx_headings_become_markdown_and_tables_are_kept():
    document = Document()
    document.add_heading("Хичээлийн хөтөлбөр", level=1)
    document.add_paragraph("Эхний догол мөр.")
    document.add_heading("Долоо хоног 1", level=2)
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Сэдэв", "Цаг"
    table.cell(1, 0).text, table.cell(1, 1).text = "RAG", "2"
    buffer = io.BytesIO()
    document.save(buffer)

    assert extract_text(buffer.getvalue(), "plan.docx") == (
        "# Хичээлийн хөтөлбөр\n\nЭхний догол мөр.\n\n## Долоо хоног 1\n\nСэдэв | Цаг\nRAG | 2"
    )


def test_lines_repeated_on_most_pages_are_dropped():
    contents = ["Эхний хуудасны текст", "Хоёр дахь нь өөр", "Гуравдугаар хэсэг", "Төгсгөлийн үг"]
    pages = [
        f"Гарчиг\n{content}\nCopyright © 2025 Publisher. {number}\nЗөвхөн X-д зориулав."
        for number, content in enumerate(contents, start=1)
    ]
    pages[0] = pages[0].removeprefix("Гарчиг\n")  # header эхний хуудсанд байхгүй ч 3/4-т давтагдана

    assert _drop_repeated_lines(pages) == contents


def test_repeated_lines_are_kept_in_short_documents():
    pages = ["Ижил мөр\nНэг", "Ижил мөр\nХоёр"]
    assert _drop_repeated_lines(pages) == pages


def test_page_ending_mid_sentence_flows_into_the_next_page():
    pages = ["Эхний хуудас өгүүлбэрийн дунд", "дуусаж энд үргэлжилнэ.", "", "Шинэ догол мөр “хашилттай.”", "Төгсгөл"]

    assert _join_pages(pages) == (
        "Эхний хуудас өгүүлбэрийн дунд\nдуусаж энд үргэлжилнэ.\n\nШинэ догол мөр “хашилттай.”\n\nТөгсгөл"
    )


def test_unsupported_type_is_rejected():
    with pytest.raises(ExtractError, match=".xlsx"):
        extract_text(b"data", "sheet.xlsx")


def test_file_without_text_is_rejected():
    with pytest.raises(ExtractError, match="текст олдсонгүй"):
        extract_text(b"  \n ", "empty.txt")
