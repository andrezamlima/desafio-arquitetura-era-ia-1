import json
import re

from fastapi import HTTPException

from ..ports import TextGenerator
from ..schemas import OrderData, TicketInput

CAPABILITY = "helpdesk-extract"
# Orçamento de latência da feature síncrona: responde (com sucesso ou erro explícito) antes de 15 s.
TIMEOUT_S = 12
ORDER_FORMAT = re.compile(r"^#\d{6}$")


class OrderExtractor:
    def __init__(self, generator: TextGenerator) -> None:
        self._generator = generator

    def extract(self, ticket: TicketInput) -> OrderData:
        text = self._generator.complete(CAPABILITY, "extract", ticket.text, TIMEOUT_S)
        data = json.loads(text)
        order_number = data.get("order_number")
        if order_number is not None and not ORDER_FORMAT.match(order_number):
            raise HTTPException(status_code=502, detail="Número de pedido em formato inválido")
        return OrderData(ticket_id=ticket.ticket_id, order_number=order_number, product=data.get("product"))
