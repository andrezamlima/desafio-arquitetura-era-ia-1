from collections.abc import Callable, Iterator
from datetime import date
from typing import Any, Protocol


class GenerationUnavailable(Exception):
    """Nenhum destino da capacidade respondeu (o gateway já esgotou retries e fallbacks)."""

    def __init__(self, capability: str, reason: str) -> None:
        super().__init__(f"{capability}: {reason}")
        self.capability = capability
        self.reason = reason


class GenerationInterrupted(Exception):
    """A geração começou a ser entregue e foi interrompida no meio do stream."""


class TextGenerator(Protocol):
    """Gera texto para uma capacidade lógica do gateway (ex.: helpdesk-classify)."""

    def complete(self, capability: str, task: str, content: str, timeout: float) -> str: ...

    def stream(self, capability: str, task: str, content: str, timeout: float) -> Iterator[str]: ...


class TicketSource(Protocol):
    """Fornece os tickets criados dentro de um período (datas inclusivas)."""

    def in_period(self, start: date, end: date) -> list[dict]: ...


class JobProgress(Protocol):
    """O que uma tarefa assíncrona enxerga do executor: reportar progresso e saber se deve parar."""

    def report(self, done: int, total: int) -> None: ...

    def cancelled(self) -> bool: ...


class JobRunner(Protocol):
    """Executa tarefas fora da requisição HTTP e guarda estado e resultado."""

    def submit(self, work: Callable[[JobProgress], Any]) -> str: ...

    def status(self, job_id: str) -> dict | None: ...

    def result(self, job_id: str) -> Any | None: ...
