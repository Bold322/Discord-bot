"""System prompt болон chunk-тай асуултыг OpenAI-ийн model-д өгч хариулт үүсгэнэ."""

from __future__ import annotations

from openai import OpenAI, OpenAIError


class GenerationError(RuntimeError):
    pass


class Generator:
    def __init__(self, api_key: str, *, model: str, client: OpenAI | None = None) -> None:
        self.model = model
        # SDK нь түр зуурын алдаан дээр (429, 5xx, сүлжээ) өөрөө дахин оролддог.
        self._client = client or OpenAI(api_key=api_key, timeout=60, max_retries=2)

    def generate(self, system_prompt: str, user_message: str) -> str:
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_message},
                ],
            )
        except OpenAIError as exc:
            raise GenerationError(f"OpenAI хүсэлт амжилтгүй боллоо ({exc})") from exc

        text = (response.choices[0].message.content or "").strip()
        if not text:
            raise GenerationError(f"{self.model} хоосон хариулт буцаалаа")
        return text
