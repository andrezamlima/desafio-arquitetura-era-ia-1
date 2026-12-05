from openai import OpenAI

from ..ports import TextGenerator


class GatewayTextGenerator(TextGenerator):
    """Único ponto da aplicação que fala com o AI Gateway (API compatível com OpenAI)."""

    def __init__(self, base_url: str, api_key: str, max_output_tokens: int) -> None:
        self._client = OpenAI(base_url=base_url, api_key=api_key)
        self._max_output_tokens = max_output_tokens

    def complete(self, capability: str, task: str, content: str) -> str:
        response = self._client.chat.completions.create(
            model=capability,
            max_tokens=self._max_output_tokens,
            messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
        )
        return response.choices[0].message.content
