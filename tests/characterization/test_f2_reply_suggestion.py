"""F2 Sugerir resposta: POST /tickets/reply-suggestion.

Na `main` o contrato mudou de JSON síncrono para streaming SSE (ADR 0004). O conteúdo
fixado é o mesmo da v1-coupled: a concatenação dos trechos é a sugestão do golden.
"""
import json

from conftest import TK42, golden, validation_errors

ROUTE = "/tickets/reply-suggestion"


def read_sse(response) -> list[tuple[str, dict]]:
    events, event = [], "message"
    for line in response.iter_lines():
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            events.append((event, json.loads(line.split(":", 1)[1])))
            event = "message"
    return events


def test_sugere_resposta_em_stream(api):
    with api.stream("POST", ROUTE, json=TK42) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events = read_sse(r)

    chunks = [data["chunk"] for event, data in events if event == "message"]
    assert len(chunks) > 1, "a sugestão deve chegar em vários trechos"
    expected = golden("f2_reply_suggestion_TK-00042.json")
    assert "".join(chunks) == expected["suggestion"]
    assert events[-1] == ("end", {"ticket_id": "TK-00042"})


def test_texto_vazio_e_recusado(api):
    r = api.post(ROUTE, json={"ticket_id": "TK-00042", "text": ""})
    assert r.status_code == 422
    assert validation_errors(r) == [(("body", "text"), "string_too_short")]
