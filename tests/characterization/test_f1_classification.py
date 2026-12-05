"""F1 Classificar ticket: POST /tickets/classification (síncrono)."""
import pytest

from conftest import TK42, validation_errors

ROUTE = "/tickets/classification"


@pytest.mark.parametrize("ticket, expected", [
    (TK42, {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}),
    ({"ticket_id": "TK-00020", "text": "Paguei o boleto de o produto e o pagamento não foi confirmado. "
      "Referente ao pedido #819335. Já tentei resolver pelo chat, sem sucesso. Fico no aguardo de uma solução."},
     {"ticket_id": "TK-00020", "category": "payment", "priority": "medium"}),
])
def test_classifica_ticket(api, ticket, expected):
    r = api.post(ROUTE, json=ticket)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    assert r.json() == expected


def test_sem_texto_e_recusado(api):
    r = api.post(ROUTE, json={"ticket_id": "TK-00042"})
    assert r.status_code == 422
    assert validation_errors(r) == [(("body", "text"), "missing")]


def test_texto_vazio_e_recusado(api):
    r = api.post(ROUTE, json={"ticket_id": "TK-00042", "text": ""})
    assert r.status_code == 422
    assert validation_errors(r) == [(("body", "text"), "string_too_short")]
