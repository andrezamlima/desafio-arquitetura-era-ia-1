"""F4 Extrair dados do pedido: POST /tickets/extraction (síncrono)."""
import pytest

from conftest import TK42, validation_errors

ROUTE = "/tickets/extraction"


@pytest.mark.parametrize("ticket, expected", [
    (TK42, {"ticket_id": "TK-00042", "order_number": "#481516", "product": None}),
    # Ticket com nota fiscal e pedido: o número certo é o do pedido.
    ({"ticket_id": "TK-00002", "text": "Tenho aqui a nota fiscal 530720. O produto veio quebrado na caixa, "
      "pedido #605065. Sou cliente da loja há bastante tempo. Fico no aguardo de uma solução."},
     {"ticket_id": "TK-00002", "order_number": "#605065", "product": None}),
    ({"ticket_id": "TK-00030", "text": "Recebi a cortina blackout e o aparelho não liga, pedido 687783. "
      "Gostaria de saber como funciona o processo. Moro em Campinas, caso ajude. Obrigado desde já."},
     {"ticket_id": "TK-00030", "order_number": "#687783", "product": "cortina blackout"}),
])
def test_extrai_dados_do_pedido(api, ticket, expected):
    r = api.post(ROUTE, json=ticket)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    assert r.json() == expected


def test_sem_ticket_id_e_recusado(api):
    r = api.post(ROUTE, json={"text": "x"})
    assert r.status_code == 422
    assert validation_errors(r) == [(("body", "ticket_id"), "missing")]
