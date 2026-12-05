"""Suíte de caracterização (Feathers): fixa o comportamento observado da v1-coupled.

Roda contra a aplicação no compose, sempre pela borda. Variáveis opcionais:
- HELPDESK_URL (padrão http://localhost:8000)
- PROVIDER_URL (padrão http://localhost:8090), usada só para /admin/reset
"""
import json
import os
from pathlib import Path

import httpx
import pytest

HELPDESK_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")
GOLDEN = Path(__file__).parent / "golden"

TK42 = {"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}


@pytest.fixture(scope="session")
def api():
    with httpx.Client(base_url=HELPDESK_URL, timeout=60) as client:
        yield client


@pytest.fixture(autouse=True)
def provider_normal():
    """Garante o provider simulado no modo normal antes de cada teste."""
    httpx.post(f"{PROVIDER_URL}/admin/reset", timeout=10).raise_for_status()


def golden(name: str) -> dict:
    return json.loads((GOLDEN / name).read_text(encoding="utf-8"))


def validation_errors(response: httpx.Response) -> list[tuple]:
    """Resumo estável de um 422 de validação do FastAPI: (loc, type)."""
    return [(tuple(e["loc"]), e["type"]) for e in response.json()["detail"]]
