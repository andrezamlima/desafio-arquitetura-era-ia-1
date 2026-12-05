from collections.abc import Iterator

from ..ports import TextGenerator
from ..schemas import TicketInput

CAPABILITY = "helpdesk-reply"
# Tempo máximo sem receber bytes do gateway (inclui a espera pelo primeiro trecho, já com
# os fallbacks do gateway). Bem abaixo dos 30 s de paciência da borda.
TIMEOUT_S = 12


class ReplySuggester:
    def __init__(self, generator: TextGenerator) -> None:
        self._generator = generator

    def stream(self, ticket: TicketInput) -> Iterator[str]:
        """Trechos da sugestão, na ordem em que o modelo os gera."""
        return self._generator.stream(CAPABILITY, "suggest", ticket.text, TIMEOUT_S)
