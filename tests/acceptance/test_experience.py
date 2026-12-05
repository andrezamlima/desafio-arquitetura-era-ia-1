"""Requisitos de experiência com o provider no modo normal, medidos pela borda."""
from support import TK42, api, follow_report, provider, read_sse, timed


def test_f1_resultado_completo_em_ate_3s(api, provider):
    r, elapsed = timed(api.post, "/tickets/classification", json=TK42)
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}
    assert elapsed <= 3


def test_f2_primeiro_trecho_em_ate_1_5s_e_antes_da_metade(api, provider):
    with api.stream("POST", "/tickets/reply-suggestion", json=TK42) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events, total = read_sse(r)
    first_chunk_at = events[0][2]
    assert events[0][0] == "message" and events[0][1]["chunk"]
    assert first_chunk_at <= 1.5
    assert first_chunk_at < total / 2
    assert events[-1][:2] == ("end", {"ticket_id": "TK-00042"})


def test_f3_mes_inteiro_aceito_em_ate_1s_e_relatorio_completo(api, provider):
    r, elapsed = timed(api.post, "/reports/topics", json={"start": "2026-08-01", "end": "2026-08-31"})
    assert r.status_code == 202
    assert elapsed <= 1
    assert r.headers["location"] and r.headers["retry-after"]

    state, body, _ = follow_report(api, r.headers["location"])
    assert state == "done", body
    assert body["total_tickets"] == 5000
    assert sum(t["count"] for t in body["topics"]) == 5000
    topics_calls = [c for c in provider.calls("topics") if c["status"] == 200]
    assert len(topics_calls) == 34  # 5000 tickets / 150 por lote
