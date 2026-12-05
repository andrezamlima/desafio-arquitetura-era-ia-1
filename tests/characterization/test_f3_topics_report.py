"""F3 Relatório de temas: POST /reports/topics.

Na `main` o contrato mudou para Asynchronous Request-Reply (ADR 0004): 202 + Location +
Retry-After, status 200 enquanto não termina, 303 para o resultado. O resultado fixado é o
mesmo da v1-coupled para o período de um dia.
"""
import time

from conftest import golden, validation_errors

ROUTE = "/reports/topics"


def wait_report(api, location: str, limit_s: float = 60) -> dict:
    deadline = time.monotonic() + limit_s
    while time.monotonic() < deadline:
        status = api.get(location)
        if status.status_code == 303:
            result = api.get(status.headers["location"])
            assert result.status_code == 200
            return result.json()
        assert status.status_code == 200
        assert status.json()["state"] in ("pending", "running"), status.json()
        time.sleep(1)
    raise AssertionError("relatório não ficou pronto a tempo")


def test_relatorio_de_um_dia(api):
    r = api.post(ROUTE, json={"start": "2026-08-01", "end": "2026-08-01"})
    assert r.status_code == 202
    assert r.headers["location"].startswith("/reports/topics/status/")
    assert int(r.headers["retry-after"]) > 0

    body = wait_report(api, r.headers["location"])
    assert body == golden("f3_topics_2026-08-01.json")
    assert body["total_tickets"] == 137


def test_periodo_invertido_e_recusado(api):
    r = api.post(ROUTE, json={"start": "2026-08-31", "end": "2026-08-01"})
    assert r.status_code == 422
    assert r.json() == {"detail": "A data inicial é posterior à data final"}


def test_data_invalida_e_recusada(api):
    r = api.post(ROUTE, json={"start": "2026-08-xx", "end": "2026-08-01"})
    assert r.status_code == 422
    assert validation_errors(r) == [(("body", "start"), "date_from_datetime_parsing")]


def test_status_desconhecido(api):
    r = api.get("/reports/topics/status/naoexiste")
    assert r.status_code == 404
