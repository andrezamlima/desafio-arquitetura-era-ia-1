from collections.abc import Iterator

import openai
from openai import OpenAI

from ..ports import GenerationInterrupted, GenerationUnavailable, TextGenerator


class GatewayTextGenerator(TextGenerator):
    """Único ponto da aplicação que fala com o AI Gateway (API compatível com OpenAI).

    Retry e fallback moram no gateway (ADR 0005): aqui o SDK roda com max_retries=0, para as
    tentativas não se multiplicarem. O timeout de cada chamada vem da feature, que é quem
    conhece o próprio orçamento de latência.
    """

    def __init__(self, base_url: str, api_key: str, max_output_tokens: int) -> None:
        self._client = OpenAI(base_url=base_url, api_key=api_key, max_retries=0)
        self._max_output_tokens = max_output_tokens

    def _request(self, capability: str, task: str, content: str) -> dict:
        return {
            "model": capability,
            "max_tokens": self._max_output_tokens,
            "messages": [{"role": "user", "content": f"TASK: {task}\n{content}"}],
        }

    def complete(self, capability: str, task: str, content: str, timeout: float) -> str:
        try:
            response = self._client.chat.completions.create(
                **self._request(capability, task, content), timeout=timeout)
        except openai.APIStatusError as error:
            raise GenerationUnavailable(capability, f"gateway respondeu {error.status_code}") from error
        except openai.APITimeoutError as error:
            raise GenerationUnavailable(capability, f"sem resposta em {timeout:g} s") from error
        except openai.APIError as error:
            raise GenerationUnavailable(capability, "falha de comunicação com o gateway") from error
        return response.choices[0].message.content

    def stream(self, capability: str, task: str, content: str, timeout: float) -> Iterator[str]:
        """Entrega o texto em trechos.

        Falha antes do primeiro trecho vira GenerationUnavailable (ainda dá para responder um
        status HTTP de erro); falha depois dele vira GenerationInterrupted (o status já foi).
        """
        try:
            chunks = self._client.chat.completions.create(
                **self._request(capability, task, content), stream=True, timeout=timeout)
        except openai.APIStatusError as error:
            raise GenerationUnavailable(capability, f"gateway respondeu {error.status_code}") from error
        except openai.APIError as error:
            raise GenerationUnavailable(capability, "falha de comunicação com o gateway") from error

        started = False
        try:
            for chunk in chunks:
                text = chunk.choices[0].delta.content if chunk.choices else None
                if text:
                    started = True
                    yield text
        except Exception as error:  # erro SSE do gateway, conexão caída, JSON truncado
            if not started:
                raise GenerationUnavailable(capability, "o stream falhou antes do primeiro trecho") from error
            raise GenerationInterrupted(str(error)) from error
        finally:
            chunks.close()
