"""Cria (ou atualiza) as chaves virtuais do gateway, sem passo manual.

Roda no serviço `gateway-init` do compose, uma vez por `docker compose up`, depois que o
gateway está saudável. É idempotente: se a chave já existe, ela é atualizada para os
valores abaixo e o gasto das chaves de demonstração volta a zero.

Os valores de cada chave estão em docs/adr/0006-governanca-chaves-orcamentos-limites.md.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

GATEWAY = os.environ.get("GATEWAY_INTERNAL_URL", "http://gateway:4000")
MASTER = os.environ["GATEWAY_MASTER_KEY"]
PUBLIC_CAPABILITIES = ["helpdesk-classify", "helpdesk-reply", "helpdesk-topics", "helpdesk-extract"]

KEYS = [
    {   # Chave do helpdesk: teto mensal corporativo (ADR 0001) e limite folgado para o relatório.
        "key": os.environ["HELPDESK_GATEWAY_KEY"],
        "key_alias": "helpdesk-app",
        "models": PUBLIC_CAPABILITIES,
        "max_budget": 50.0,
        "budget_duration": "30d",
        "rpm_limit": 600,
    },
    {   # Demonstração de orçamento: a 1ª classificação (~US$ 0,00016) estoura US$ 0,0001.
        "key": os.environ["DEMO_BUDGET_GATEWAY_KEY"],
        "key_alias": "demo-budget",
        "models": ["helpdesk-classify"],
        "max_budget": 0.0001,
        "spend": 0.0,
    },
    {   # Demonstração de limite de requisições: 2 por minuto.
        "key": os.environ["DEMO_RPM_GATEWAY_KEY"],
        "key_alias": "demo-rpm",
        "models": ["helpdesk-classify"],
        "rpm_limit": 2,
        "spend": 0.0,
    },
]


def call(path: str, body: dict | None = None) -> tuple[int, str]:
    request = urllib.request.Request(
        GATEWAY + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {MASTER}", "Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()
    except (urllib.error.URLError, OSError) as error:
        return 0, str(error)


def wait_for_gateway() -> None:
    for _ in range(120):
        status, _ = call("/health/readiness")
        if status == 200:
            return
        time.sleep(1)
    sys.exit("gateway não ficou pronto")


def main() -> None:
    wait_for_gateway()
    for spec in KEYS:
        status, body = call("/key/info?key=" + spec["key"])
        if status == 200:
            status, body = call("/key/update", spec)
            action = "atualizada"
        else:
            status, body = call("/key/generate", {k: v for k, v in spec.items() if k != "spend"})
            action = "criada"
        if status != 200:
            sys.exit(f"falha na chave {spec['key_alias']}: {status} {body}")
        print(f"chave {spec['key_alias']} {action}", flush=True)


if __name__ == "__main__":
    main()
