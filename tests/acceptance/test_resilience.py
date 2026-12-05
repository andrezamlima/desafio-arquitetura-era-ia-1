"""Timeout, retry e fallback (ADR 0005), conferidos em /admin/calls."""
import pytest

from support import api, provider, LARGE, MAX_ATTEMPTS_PER_DESTINATION, TK42, read_sse, request_report, timed

OTHER = {"openai": "anthropic", "anthropic": "openai"}


def assert_primary_then_backup(calls, primary_provider):
    primary = [c for c in calls if c["model"] == LARGE[primary_provider]]
    backup = [c for c in calls if c["model"] == LARGE[OTHER[primary_provider]]]
    assert 1 <= len(primary) <= MAX_ATTEMPTS_PER_DESTINATION
    assert all(c["status"] == 500 for c in primary)
    assert backup and backup[-1]["status"] == 200
    assert calls.index(primary[-1]) < calls.index(backup[-1])


# ---------- primário de cada capacidade em error_500: fallback técnico ----------

def test_f1_primario_fora_usa_large_do_outro_provider(api, provider):
    provider.fail("openai", "error_500")
    r = api.post("/tickets/classification", json=TK42)
    assert r.status_code == 200 and r.json()["category"] == "delivery"
    assert_primary_then_backup(provider.calls("classify"), "openai")


def test_f2_primario_fora_usa_large_do_outro_provider(api, provider):
    provider.fail("anthropic", "error_500")
    with api.stream("POST", "/tickets/reply-suggestion", json=TK42) as r:
        assert r.status_code == 200
        events, _ = read_sse(r)
    assert events[-1][0] == "end"
    assert_primary_then_backup(provider.calls("suggest"), "anthropic")


def test_f3_primario_fora_usa_large_do_outro_provider(api, provider):
    provider.fail("anthropic", "error_500")
    state, body, _ = request_report(api)
    assert state == "done" and body["total_tickets"] == 137
    assert_primary_then_backup(provider.calls("topics"), "anthropic")


def test_f4_primario_fora_usa_large_do_outro_provider(api, provider):
    provider.fail("openai", "error_500")
    r = api.post("/tickets/extraction", json=TK42)
    assert r.status_code == 200 and r.json()["order_number"] == "#481516"
    assert_primary_then_backup(provider.calls("extract"), "openai")


# ---------- os dois large em error_500: tabela de fallback do README ----------

@pytest.fixture
def no_large(provider):
    provider.fail("openai", "error_500", LARGE["openai"])
    provider.fail("anthropic", "error_500", LARGE["anthropic"])
    return provider


def test_sem_large_f1_responde_com_mini(api, no_large):
    r = api.post("/tickets/classification", json=TK42)
    assert r.status_code == 200
    assert no_large.calls("classify")[-1]["model"] == "gpt-fake-mini"


def test_sem_large_f2_responde_com_mini(api, no_large):
    with api.stream("POST", "/tickets/reply-suggestion", json=TK42) as r:
        assert r.status_code == 200
        events, _ = read_sse(r)
    assert events[-1][0] == "end"
    assert no_large.calls("suggest")[-1]["model"] == "gpt-fake-mini"


def test_sem_large_f3_responde_com_mini(api, no_large):
    state, body, _ = request_report(api)
    assert state == "done" and body["total_tickets"] == 137
    assert {c["model"] for c in no_large.calls("topics") if c["status"] == 200} == {"gpt-fake-mini"}


def test_sem_large_f4_falha_explicitamente(api, no_large):
    r, elapsed = timed(api.post, "/tickets/extraction", json=TK42)
    assert r.status_code == 503
    assert r.json()["capability"] == "helpdesk-extract"
    assert elapsed <= 15
    assert "gpt-fake-mini" not in {c["model"] for c in no_large.calls("extract")}
    for model in LARGE.values():
        assert len([c for c in no_large.calls("extract") if c["model"] == model]) <= MAX_ATTEMPTS_PER_DESTINATION


# ---------- falhas totais, travamentos e erro no meio do stream ----------

def test_f3_com_os_dois_providers_fora_falha_com_motivo_em_ate_60s(api, provider):
    provider.fail("openai", "error_500")
    provider.fail("anthropic", "error_500")
    state, body, elapsed = request_report(api, "2026-08-01", "2026-08-31")
    assert state == "failed"
    assert body["reason"]
    assert elapsed <= 60


def test_f1_com_primario_travado_responde_em_ate_15s(api, provider):
    provider.fail("openai", "timeout")
    r, elapsed = timed(api.post, "/tickets/classification", json=TK42)
    assert r.status_code in (200, 503)
    assert elapsed <= 15


def test_f2_erro_no_meio_do_stream_vira_evento_error(api, provider):
    provider.fail("anthropic", "midstream_error")
    with api.stream("POST", "/tickets/reply-suggestion", json=TK42) as r:
        assert r.status_code == 200
        events, _ = read_sse(r)
    assert events[0][0] == "message"
    assert events[-1][:2] == ("error", {"ticket_id": "TK-00042", "message": "A geração foi interrompida"})


def test_f2_com_primario_lento_nao_termina_em_504(api, provider):
    provider.fail("anthropic", "slow")
    with api.stream("POST", "/tickets/reply-suggestion", json=TK42) as r:
        assert r.status_code == 200
        events, _ = read_sse(r)
    assert events[-1][0] == "end"
