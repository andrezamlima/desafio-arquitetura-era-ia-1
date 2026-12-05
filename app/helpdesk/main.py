import os

from fastapi import FastAPI

from .adapters.gateway import GatewayTextGenerator
from .adapters.ticket_file import JsonlTicketSource
from .features.classification import Classifier
from .features.extraction import OrderExtractor
from .features.report import TopicsReporter
from .features.suggestion import ReplySuggester
from .schemas import (Classification, OrderData, PeriodInput, ReplySuggestion, TicketInput,
                      TopicsReport)

# Ponto de composição: único lugar que lê o ambiente e monta as dependências.
GATEWAY_URL = os.environ["GATEWAY_URL"]
GATEWAY_KEY = os.environ["GATEWAY_KEY"]
TICKETS_FILE = os.environ.get("TICKETS_FILE", "/data/tickets.jsonl")
TICKETS_PER_CALL = int(os.environ.get("TICKETS_PER_CALL", "150"))
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "2000"))

generator = GatewayTextGenerator(base_url=GATEWAY_URL, api_key=GATEWAY_KEY,
                                 max_output_tokens=MAX_OUTPUT_TOKENS)
ticket_source = JsonlTicketSource(TICKETS_FILE)

classifier = Classifier(generator)
reply_suggester = ReplySuggester(generator)
order_extractor = OrderExtractor(generator)
topics_reporter = TopicsReporter(generator, ticket_source, batch_size=TICKETS_PER_CALL)

app = FastAPI(title="Helpdesk")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classifier.classify(ticket)


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> ReplySuggestion:
    return reply_suggester.suggest(ticket)


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return order_extractor.extract(ticket)


@app.post("/reports/topics")
def topics_report(period: PeriodInput) -> TopicsReport:
    return topics_reporter.topics(period)
