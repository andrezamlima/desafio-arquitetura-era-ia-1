import json
from concurrent.futures import ThreadPoolExecutor, as_completed

from fastapi import HTTPException

from ..ports import GenerationUnavailable, JobProgress, TextGenerator, TicketSource
from ..schemas import PeriodInput, Topic, TopicsReport

CAPABILITY = "helpdesk-topics"
# Um lote de 150 tickets leva ~10 s no modelo large; a cadeia do gateway pode somar
# primário + backup + economy. O prazo total da tarefa é do executor assíncrono.
CALL_TIMEOUT_S = 60


class ReportFailed(Exception):
    """O relatório não pôde ser concluído; a mensagem é o motivo mostrado ao cliente."""


class TopicsReporter:
    def __init__(self, generator: TextGenerator, tickets: TicketSource, batch_size: int,
                 concurrency: int) -> None:
        self._generator = generator
        self._tickets = tickets
        self._batch_size = batch_size
        self._concurrency = concurrency

    @staticmethod
    def validate(period: PeriodInput) -> None:
        if period.start > period.end:
            raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")

    def topics(self, period: PeriodInput, progress: JobProgress) -> TopicsReport:
        self.validate(period)
        selected = self._tickets.in_period(period.start, period.end)
        batches = [selected[i:i + self._batch_size] for i in range(0, len(selected), self._batch_size)]
        done = 0
        progress.report(done, len(selected))

        def analyse(batch: list[dict]) -> dict:
            if progress.cancelled():
                raise ReportFailed("tarefa cancelada")
            content = "\n".join(f"[{t['id']}] {t['text']}" for t in batch)
            return json.loads(self._generator.complete(CAPABILITY, "topics", content, CALL_TIMEOUT_S))

        # O mês inteiro não cabe numa chamada: lotes em paralelo, com concorrência limitada.
        # Os resultados são fundidos na ordem dos lotes, o que mantém o relatório determinístico.
        answers: list[dict | None] = [None] * len(batches)
        pool = ThreadPoolExecutor(max_workers=self._concurrency, thread_name_prefix="topics")
        futures = {pool.submit(analyse, batch): index for index, batch in enumerate(batches)}
        try:
            for future in as_completed(futures):
                index = futures[future]
                try:
                    answers[index] = future.result()
                except GenerationUnavailable as error:
                    raise ReportFailed(f"lote {index + 1}/{len(batches)}: nenhum modelo disponível "
                                       f"({error.reason})") from error
                done += len(batches[index])
                progress.report(done, len(selected))
        finally:
            # Em caso de falha, lotes ainda não iniciados não chegam a chamar o gateway.
            pool.shutdown(wait=False, cancel_futures=True)

        totals: dict[str, dict] = {}
        for answer in answers:
            for item in answer["topics"]:
                current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
                current["count"] += item["count"]
                current["examples"] = (current["examples"] + item["examples"])[:3]

        items = [Topic(topic=name, **data) for name, data in totals.items()]
        items.sort(key=lambda t: (-t.count, t.topic))
        return TopicsReport(start=period.start, end=period.end, total_tickets=len(selected), topics=items)
