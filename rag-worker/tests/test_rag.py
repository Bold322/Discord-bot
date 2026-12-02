from types import SimpleNamespace

import pytest
from openai import OpenAIError

from rag_worker.generate import GenerationError, Generator
from rag_worker.prompt import NOT_FOUND_ANSWER, SYSTEM_PROMPT, build_user_message
from rag_worker.rag import RagService
from rag_worker.retrieve import RetrievedChunk

CHUNKS = [
    RetrievedChunk("Building Everyday Bravery", "R2504Q.PDF", 2, "Courage is not an innate trait.", 0.617),
    RetrievedChunk('Гарын авлага "A&B"', "guide.md", 0, "Хоёр дахь хэсэг.", 0.52),
]


class FakeEmbedder:
    def __init__(self):
        self.texts = []

    def embed(self, texts):
        self.texts.extend(texts)
        return [[0.1, 0.2] for _ in texts]


class FakeGenerator:
    def __init__(self):
        self.calls = []

    def generate(self, system_prompt, user_message):
        self.calls.append((system_prompt, user_message))
        return "Зориг бол хөгжүүлж болох чадвар."


def test_user_message_wraps_chunks_and_question():
    message = build_user_message("Зориг төрөлхийн үү?", CHUNKS)

    assert message == (
        "<context>\n"
        '<excerpt number="1" document="Building Everyday Bravery">\nCourage is not an innate trait.\n</excerpt>\n\n'
        '<excerpt number="2" document="Гарын авлага &quot;A&amp;B&quot;">\nХоёр дахь хэсэг.\n</excerpt>\n'
        "</context>\n\n"
        "<question>\nЗориг төрөлхийн үү?\n</question>"
    )


def test_ask_embeds_question_searches_and_generates_from_chunks():
    embedder, generator, searched = FakeEmbedder(), FakeGenerator(), []

    def search(embedding):
        searched.append(embedding)
        return CHUNKS

    answer = RagService(embedder=embedder, generator=generator, search=search).ask("Зориг төрөлхийн үү?")

    assert embedder.texts == ["Зориг төрөлхийн үү?"]
    assert searched == [[0.1, 0.2]]
    assert generator.calls == [(SYSTEM_PROMPT, build_user_message("Зориг төрөлхийн үү?", CHUNKS))]
    assert (answer.text, answer.found, answer.chunks) == ("Зориг бол хөгжүүлж болох чадвар.", True, CHUNKS)


def test_ask_without_matching_chunks_does_not_call_the_model():
    generator = FakeGenerator()

    answer = RagService(embedder=FakeEmbedder(), generator=generator, search=lambda embedding: []).ask("Цаг агаар?")

    assert generator.calls == []
    assert (answer.text, answer.found, answer.chunks) == (NOT_FOUND_ANSWER, False, [])


class FakeOpenAI:
    """openai.OpenAI-ийн `chat.completions.create`-ийг орлоно."""

    def __init__(self, content=None, error=None):
        self.requests = []
        self._content, self._error = content, error
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        if self._error:
            raise self._error
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self._content))])


def test_generator_sends_system_and_user_messages():
    client = FakeOpenAI(content="  Хариулт.\n")

    text = Generator("key", model="gpt-4.1", client=client).generate("SYSTEM", "USER")

    assert text == "Хариулт."
    assert client.requests == [
        {
            "model": "gpt-4.1",
            "messages": [{"role": "system", "content": "SYSTEM"}, {"role": "user", "content": "USER"}],
        }
    ]


@pytest.mark.parametrize("client", [FakeOpenAI(content=None), FakeOpenAI(content="  "), FakeOpenAI(error=OpenAIError("boom"))])
def test_generator_raises_on_empty_answer_or_api_error(client):
    with pytest.raises(GenerationError):
        Generator("key", model="gpt-4.1", client=client).generate("SYSTEM", "USER")
