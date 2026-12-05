import json
import os
from collections.abc import Iterator

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from .adapters.gateway import GatewayTextGenerator
from .adapters.memory_jobs import InMemoryJobRunner
from .adapters.ticket_file import JsonlTicketSource
from .features.classification import Classifier
from .features.extraction import OrderExtractor
from .features.report import TopicsReporter
from .features.suggestion import ReplySuggester
from .ports import GenerationInterrupted, GenerationUnavailable
from .schemas import Classification, OrderData, PeriodInput, TicketInput, TopicsReport

# Ponto de composição: único lugar que lê o ambiente e monta as dependências.
GATEWAY_URL = os.environ["GATEWAY_URL"]
GATEWAY_KEY = os.environ["GATEWAY_KEY"]
TICKETS_FILE = os.environ.get("TICKETS_FILE", "/data/tickets.jsonl")
TICKETS_PER_CALL = int(os.environ.get("TICKETS_PER_CALL", "150"))
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "2000"))
REPORT_CONCURRENCY = int(os.environ.get("REPORT_CONCURRENCY", "17"))
REPORT_DEADLINE_S = float(os.environ.get("REPORT_DEADLINE_S", "55"))
REPORT_RETRY_AFTER_S = 5

generator = GatewayTextGenerator(base_url=GATEWAY_URL, api_key=GATEWAY_KEY,
                                 max_output_tokens=MAX_OUTPUT_TOKENS)
ticket_source = JsonlTicketSource(TICKETS_FILE)
jobs = InMemoryJobRunner(deadline_s=REPORT_DEADLINE_S)

classifier = Classifier(generator)
reply_suggester = ReplySuggester(generator)
order_extractor = OrderExtractor(generator)
topics_reporter = TopicsReporter(generator, ticket_source, batch_size=TICKETS_PER_CALL,
                                 concurrency=REPORT_CONCURRENCY)

app = FastAPI(title="Helpdesk")


@app.exception_handler(GenerationUnavailable)
def generation_unavailable(_: Request, error: GenerationUnavailable) -> JSONResponse:
    """Sem modelo aceitável para a capacidade (o gateway esgotou retries e fallbacks)."""
    return JSONResponse(status_code=503, headers={"Retry-After": "30"}, content={
        "detail": "Serviço de IA indisponível para esta operação. Tente novamente em instantes.",
        "capability": error.capability,
        "reason": error.reason,
    })


@app.get("/health")
def health():
    return {"status": "ok"}


# ---------------- F1: síncrono ----------------
@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classifier.classify(ticket)


# ---------------- F2: streaming (SSE) ----------------
def sse(event: str | None, data: dict) -> str:
    head = f"event: {event}\n" if event else ""
    return f"{head}data: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput):
    chunks = reply_suggester.stream(ticket)
    # Espera o primeiro trecho antes de abrir o stream: se nenhum modelo responder,
    # ainda dá para devolver um 503 explícito em vez de um 200 vazio.
    first = next(chunks, None)

    def events() -> Iterator[str]:
        try:
            if first is not None:
                yield sse(None, {"chunk": first})
            for chunk in chunks:
                yield sse(None, {"chunk": chunk})
        except (GenerationInterrupted, GenerationUnavailable):
            yield sse("error", {"ticket_id": ticket.ticket_id, "message": "A geração foi interrompida"})
            return
        yield sse("end", {"ticket_id": ticket.ticket_id})

    # X-Accel-Buffering: no impede que proxies nginx (a borda) acumulem os trechos.
    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------- F3: Asynchronous Request-Reply ----------------
@app.post("/reports/topics", status_code=202)
def request_topics_report(period: PeriodInput) -> JSONResponse:
    topics_reporter.validate(period)
    job_id = jobs.submit(lambda progress: topics_reporter.topics(period, progress))
    status_url = f"/reports/topics/status/{job_id}"
    return JSONResponse(status_code=202, content={"id": job_id, "state": "pending", "status": status_url},
                        headers={"Location": status_url, "Retry-After": str(REPORT_RETRY_AFTER_S)})


@app.get("/reports/topics/status/{job_id}")
def topics_report_status(job_id: str):
    status = jobs.status(job_id)
    if status is None:
        return JSONResponse(status_code=404, content={"detail": "Relatório não encontrado"})
    if status["state"] == "done":
        return RedirectResponse(url=f"/reports/topics/{job_id}", status_code=303)
    headers = {"Retry-After": str(REPORT_RETRY_AFTER_S)} if status["state"] != "failed" else {}
    return JSONResponse(status_code=200, content=status, headers=headers)


@app.get("/reports/topics/{job_id}", response_model=TopicsReport)
def topics_report_result(job_id: str):
    report = jobs.result(job_id)
    if report is not None:
        return report
    if jobs.status(job_id) is None:
        return JSONResponse(status_code=404, content={"detail": "Relatório não encontrado"})
    return JSONResponse(status_code=409, content={"detail": "Relatório ainda não está pronto",
                                                  "status": f"/reports/topics/status/{job_id}"})


# ---------------- F4: síncrono ----------------
@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return order_extractor.extract(ticket)
