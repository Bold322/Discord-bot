import re

import pytest

from rag_worker.chunker import chunk_text, normalize


def sentences(count: int, prefix: str = "Өгүүлбэр") -> list[str]:
    return [f"{prefix} дугаар {i} нь энд байна." for i in range(count)]


def first_sentence(text: str) -> str:
    return re.split(r"(?<=\.)\s+", text)[0]


def test_empty_text_gives_no_chunks():
    assert chunk_text("") == []
    assert chunk_text("  \n\n \t ") == []


def test_short_text_is_one_chunk():
    chunks = chunk_text("Сайн байна уу. Энэ бол богино текст.", chunk_size=200, chunk_overlap=20)
    assert [c.text for c in chunks] == ["Сайн байна уу. Энэ бол богино текст."]
    assert chunks[0].index == 0


def test_chunks_never_exceed_chunk_size():
    text = "\n\n".join(" ".join(sentences(8, f"Бүлэг{p}")) for p in range(12))
    chunks = chunk_text(text, chunk_size=300, chunk_overlap=60)
    assert len(chunks) > 1
    assert all(len(c.text) <= 300 for c in chunks)
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_no_sentence_is_lost():
    all_sentences = sentences(60)
    chunks = chunk_text(" ".join(all_sentences), chunk_size=250, chunk_overlap=50)
    joined = "\n".join(c.text for c in chunks)
    assert all(sentence in joined for sentence in all_sentences)


def test_neighbouring_chunks_overlap_on_sentence_boundaries():
    all_sentences = sentences(40)
    chunks = chunk_text(" ".join(all_sentences), chunk_size=250, chunk_overlap=80)
    for before, after in zip(chunks, chunks[1:]):
        assert first_sentence(after.text) in before.text, "дараагийн chunk өмнөхийн төгсгөлийн өгүүлбэрээр эхлэх ёстой"


def test_overlap_is_taken_from_the_end_of_a_large_paragraph():
    paragraphs = [" ".join(sentences(6, f"Догол{p}")) for p in range(4)]  # тус бүр ~175 тэмдэгт
    chunks = chunk_text("\n\n".join(paragraphs), chunk_size=320, chunk_overlap=60)
    assert len(chunks) > 1
    for before, after in zip(chunks, chunks[1:]):
        assert before.text.endswith(first_sentence(after.text)), "давхцал нь өмнөх догол мөрийн сүүлийн өгүүлбэр байх ёстой"


def test_zero_overlap_repeats_nothing():
    all_sentences = sentences(40)
    chunks = chunk_text(" ".join(all_sentences), chunk_size=250, chunk_overlap=0)
    assert " ".join(c.text for c in chunks) == " ".join(all_sentences)


def test_heading_starts_a_new_chunk_when_current_is_half_full():
    intro = " ".join(sentences(8, "Оршил"))  # ~230 тэмдэгт: chunk-ийн талаас илүү
    body = " ".join(sentences(3, "Агуулга"))
    text = f"# Нэгдүгээр бүлэг\n\n{intro}\n\n## Хоёрдугаар бүлэг\n\n{body}"
    chunks = chunk_text(text, chunk_size=300, chunk_overlap=50)
    assert len(chunks) == 2
    assert chunks[0].text.startswith("# Нэгдүгээр бүлэг")
    assert chunks[1].text.startswith("## Хоёрдугаар бүлэг")
    assert "Оршил" not in chunks[1].text, "гарчгаар эхэлсэн chunk өмнөх хэсгээс давхцал авахгүй"


def test_heading_is_not_left_alone_before_a_paragraph_that_fills_a_chunk():
    intro = " ".join(sentences(8, "Оршил"))  # талаас илүү: гарчиг шинэ chunk эхлүүлнэ
    body = " ".join(sentences(9, "Агуулга"))
    body += " " + "я" * (300 - len(body) - 2) + "."  # яг 300 тэмдэгт: гарчигтай хамт багтахгүй
    chunks = chunk_text(f"{intro}\n\n## Бүлэг\n\n{body}", chunk_size=300, chunk_overlap=50)

    assert all(len(c.text) <= 300 for c in chunks)
    heading_chunk = next(c for c in chunks if c.text.startswith("## Бүлэг"))
    assert "Агуулга дугаар 0 нь энд байна." in heading_chunk.text
    assert len(heading_chunk.text) > 150


def test_chunk_does_not_end_with_a_heading():
    intro = " ".join(sentences(3, "Оршил"))  # талаас бага: гарчиг эхлээд энэ chunk-д нэмэгдэнэ
    body = " ".join(sentences(8, "Агуулга"))  # нэг догол мөр, intro-той хамт багтахгүй
    chunks = chunk_text(f"{intro}\n\n## Бүлэг\n\n{body}", chunk_size=300, chunk_overlap=50)

    assert [c.text for c in chunks] == [intro, f"## Бүлэг\n\n{body}"]


def test_hard_wrapped_text_is_split_at_sentence_ends_not_line_ends():
    # PDF-ээс гарсан текст: өгүүлбэр мөрийн дундуур таслагдсан, хоосон мөргүй.
    words = " ".join(sentences(30)).split(" ")
    wrapped = "\n".join(" ".join(words[i : i + 7]) for i in range(0, len(words), 7))
    chunks = chunk_text(wrapped, chunk_size=250, chunk_overlap=0)

    assert len(chunks) > 1
    assert all(c.text.endswith(".") for c in chunks)
    assert all(c.text.startswith("Өгүүлбэр") for c in chunks)


def test_very_long_word_is_cut_by_characters():
    chunks = chunk_text("x" * 1000, chunk_size=300, chunk_overlap=50)
    assert all(len(c.text) <= 300 for c in chunks)
    assert len("".join(c.text for c in chunks)) >= 1000


def test_normalize_cleans_line_endings_and_nul():
    assert normalize("a\r\nb\rc\x00  \n\n\n\nd  ") == "a\nb\nc\n\nd"


@pytest.mark.parametrize("size, overlap", [(0, 0), (100, 100), (100, -1), (100, 150)])
def test_invalid_sizes_are_rejected(size, overlap):
    with pytest.raises(ValueError):
        chunk_text("текст", chunk_size=size, chunk_overlap=overlap)
