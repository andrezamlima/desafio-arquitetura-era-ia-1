from datetime import date
from typing import Protocol


class TextGenerator(Protocol):
    """Gera texto para uma capacidade lógica do gateway (ex.: helpdesk-classify)."""

    def complete(self, capability: str, task: str, content: str) -> str: ...


class TicketSource(Protocol):
    """Fornece os tickets criados dentro de um período (datas inclusivas)."""

    def in_period(self, start: date, end: date) -> list[dict]: ...
