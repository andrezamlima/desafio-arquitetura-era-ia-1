"""Apoio dos testes de aceite da `main`: requisitos de experiência, fallback e governança.

Rodam contra o compose, pela borda (localhost:8000). Provocam falhas pelo /admin do
provider simulado e conferem o efeito em /admin/calls.
"""
import json
import os
import time

import httpx
import pytest

HELPDESK_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")
GATEWAY_URL = os.environ.get("GATEWAY_PUBLIC_URL", "http://localhost:4000")
GATEWAY_MASTER_KEY = os.environ.get("GATEWAY_MASTER_KEY", "sk-gateway-master-0001")

TK42 = {"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}
LARGE = {"openai": "gpt-fake-large", "anthropic": "claude-fake-large"}
MAX_ATTEMPTS_PER_DESTINATION = 2  # declarado no README (1 tentativa + 1 retry)


class Provider:
    def reset(self) -> None:
        httpx.post(f"{PROVIDER_URL}/admin/reset", timeout=10).raise_for_status()

    def fail(self, provider: str, mode: str, model: str | None = None) -> None:
        body = {"provider": provider, "mode": mode} | ({"model": model} if model else {})
        httpx.post(f"{PROVIDER_URL}/admin/failures", json=body, timeout=10).raise_for_status()

    def calls(self, task: str | None = None) -> list[dict]:
        """Chamadas recebidas pelo provider, da mais antiga para a mais recente."""
        items = httpx.get(f"{PROVIDER_URL}/admin/calls", params={"last": 5000}, timeout=10).json()
        items.reverse()
        return [c for c in items if task is None or c["task"] == task]


@pytest.fixture
def provider():
    p = Provider()
    p.reset()
    yield p
    p.reset()


@pytest.fixture(scope="session")
def api():
    with httpx.Client(base_url=HELPDESK_URL, timeout=90) as client:
        yield client


def timed(fn, *args, **kwargs):
    start = time.monotonic()
    result = fn(*args, **kwargs)
    return result, time.monotonic() - start


def read_sse(response) -> tuple[list[tuple[str, dict, float]], float]:
    """Lê um stream SSE. Devolve [(evento, dados, segundos desde o início)] e a duração total."""
    start = time.monotonic()
    events, event = [], "message"
    for line in response.iter_lines():
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            events.append((event, json.loads(line.split(":", 1)[1]), time.monotonic() - start))
            event = "message"
    return events, time.monotonic() - start


def request_report(api, start="2026-08-01", end="2026-08-01", limit_s=70):
    """Pede o relatório e acompanha o status. Devolve (estado final, corpo, segundos até o fim)."""
    began = time.monotonic()
    r = api.post("/reports/topics", json={"start": start, "end": end})
    assert r.status_code == 202, r.text
    state, body, _ = follow_report(api, r.headers["location"], limit_s)
    return state, body, time.monotonic() - began


def follow_report(api, location, limit_s=70):
    """Acompanha a URL de status até done (segue o 303) ou failed."""
    began = time.monotonic()
    body = None
    while time.monotonic() - began < limit_s:
        status = api.get(location)
        if status.status_code == 303:
            result = api.get(status.headers["location"])
            assert result.status_code == 200
            return "done", result.json(), time.monotonic() - began
        assert status.status_code == 200, status.text
        body = status.json()
        assert body["state"] in ("pending", "running", "failed"), body
        if body["state"] == "failed":
            return "failed", body, time.monotonic() - began
        time.sleep(1)
    raise AssertionError(f"relatório preso em {body}")
