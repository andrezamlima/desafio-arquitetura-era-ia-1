"""F3 Relatório de temas: POST /reports/topics (na v1, síncrono com JSON).

O mês inteiro não cabe nos 30 s da borda na v1 (ver Diagnóstico); a caracterização
fixa o comportamento com um período de um dia (137 tickets, 1 lote).
"""
from conftest import golden, validation_errors

ROUTE = "/reports/topics"


def test_relatorio_de_um_dia(api):
    r = api.post(ROUTE, json={"start": "2026-08-01", "end": "2026-08-01"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    body = r.json()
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
