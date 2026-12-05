"""Orçamento e limite de requisições (ADR 0006): recusa no gateway, antes do provider."""
import httpx

from support import GATEWAY_MASTER_KEY, GATEWAY_URL, provider

BUDGET_KEY = "sk-demo-budget-0001"
RPM_KEY = "sk-demo-rpm-0001"


def classify_via_gateway(key: str) -> httpx.Response:
    return httpx.post(f"{GATEWAY_URL}/v1/chat/completions", timeout=30,
                      headers={"Authorization": f"Bearer {key}"},
                      json={"model": "helpdesk-classify",
                            "messages": [{"role": "user", "content": "TASK: classify\nPedido atrasado"}]})


def test_orcamento_estourado_e_recusado_antes_do_provider(provider):
    # Zera o gasto da chave de demonstração para o teste ser repetível.
    httpx.post(f"{GATEWAY_URL}/key/update", headers={"Authorization": f"Bearer {GATEWAY_MASTER_KEY}"},
               json={"key": BUDGET_KEY, "spend": 0}, timeout=30).raise_for_status()

    assert classify_via_gateway(BUDGET_KEY).status_code == 200  # consome ~US$ 0,00016 de 0,0001
    before = len(provider.calls())
    refused = classify_via_gateway(BUDGET_KEY)
    assert refused.status_code in (400, 429)
    assert "budget" in refused.text.lower()
    assert len(provider.calls()) == before


def test_limite_de_requisicoes_e_recusado_antes_do_provider(provider):
    responses = []
    for _ in range(4):
        before = len(provider.calls())
        r = classify_via_gateway(RPM_KEY)
        responses.append((r.status_code, len(provider.calls()) - before, r.text))
    refused = [(status, new_calls) for status, new_calls, _ in responses if status == 429]
    assert refused, responses
    assert all(new_calls == 0 for _, new_calls in refused)
    assert sum(1 for status, _, _ in responses if status == 200) <= 2
