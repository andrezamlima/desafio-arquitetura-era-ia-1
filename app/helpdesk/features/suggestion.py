from ..ports import TextGenerator
from ..schemas import ReplySuggestion, TicketInput

CAPABILITY = "helpdesk-reply"


class ReplySuggester:
    def __init__(self, generator: TextGenerator) -> None:
        self._generator = generator

    def suggest(self, ticket: TicketInput) -> ReplySuggestion:
        text = self._generator.complete(CAPABILITY, "suggest", ticket.text)
        return ReplySuggestion(ticket_id=ticket.ticket_id, suggestion=text)
