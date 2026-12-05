"""F2 Sugerir resposta: POST /tickets/reply-suggestion (na v1, síncrono com JSON)."""
from conftest import TK42, golden, validation_errors

ROUTE = "/tickets/reply-suggestion"


def test_sugere_resposta(api):
    r = api.post(ROUTE, json=TK42)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    assert r.json() == golden("f2_reply_suggestion_TK-00042.json")


def test_texto_vazio_e_recusado(api):
    r = api.post(ROUTE, json={"ticket_id": "TK-00042", "text": ""})
    assert r.status_code == 422
    assert validation_errors(r) == [(("body", "text"), "string_too_short")]
