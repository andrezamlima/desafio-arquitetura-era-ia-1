# 0006. Chaves virtuais do gateway com orçamento, limite de requisições e acesso por capacidade

- Status: aceita
- Data: 2026-12-05
- Nível: solução

## Contexto

Na v1, as chaves dos providers ficam na aplicação e não há nenhum controle de gasto ou de volume. A política corporativa ([0001](0001-politica-de-providers-e-teto-de-gasto.md)) define teto mensal por aplicação e credenciais só no gateway. O requisito pede pelo menos uma chave com orçamento e uma com limite de requisições, com a recusa acontecendo **antes** de a requisição chegar ao provider.

O LiteLLM só aplica orçamento se souber o preço do modelo. Os modelos simulados não estão na tabela de preços dele, e sem declaração o custo dá zero e o orçamento nunca estoura.

## Opções consideradas

1. Limites na aplicação (contador próprio de tokens e requisições).
2. Chaves virtuais do gateway, com orçamento e `rpm_limit` por chave, persistidos em banco.
3. Só a chave mestra do gateway, sem limites.

## Decisão

Opção 2. Toda chave é criada automaticamente na subida pelo serviço `gateway-init` (`gateway/bootstrap_keys.py`, idempotente):

| chave (`.env.example`) | uso | capacidades permitidas | orçamento | limite |
|---|---|---|---|---|
| `GATEWAY_MASTER_KEY` | administração do gateway; **nunca** vai para a aplicação | todas | — | — |
| `HELPDESK_GATEWAY_KEY` (`sk-helpdesk-app-0001`) | serviço `app` | só as 4 públicas (`helpdesk-*`) | **US$ 50 / 30 dias** (teto corporativo) | 600 req/min (o relatório do mês faz 34 chamadas em ~20 s) |
| `DEMO_BUDGET_GATEWAY_KEY` (`sk-demo-budget-0001`) | demonstração de orçamento | `helpdesk-classify` | **US$ 0,0001** (uma classificação custa ~US$ 0,00014) | — |
| `DEMO_RPM_GATEWAY_KEY` (`sk-demo-rpm-0001`) | demonstração de limite | `helpdesk-classify` | — | **2 req/min** |

- Os **preços** dos 4 modelos físicos estão declarados em cada destino de `gateway/config.yaml` (`input_cost_per_token`/`output_cost_per_token`, copiados do README do provider), para que o gasto seja real.
- A restrição de `models` faz com que a aplicação não consiga chamar os destinos internos (`*-backup`, `*-economy`) diretamente: ela pede a capacidade, e quem decide o destino é o gateway. Tentar resulta em `403`.
- Recusas: orçamento estourado → `429 budget_exceeded`; acima do limite → `429 Rate limit exceeded`. As duas acontecem na autenticação da chave, antes do roteamento.

## Consequências

- O gasto de cada aplicação fica visível e limitado num lugar só (`GET /key/info?key=...` com a chave mestra).
- O banco vira dependência do gateway ([0007](0007-servicos-de-suporte-do-gateway.md)).
- O gasto é contado depois da resposta: a chamada que ultrapassa o orçamento é concluída, e a recusa vale a partir da próxima. Com orçamento de US$ 50 isso é irrelevante; na chave de demonstração, a 1ª chamada passa e a 2ª é recusada.
- O limite por minuto é contado em memória no gateway (uma réplica). Com várias réplicas seria preciso Redis, o que está fora do escopo.

## Evidência

`pytest tests/acceptance/test_governance.py` e o "Roteiro de governança" do README: a chave de orçamento responde `200` na 1ª chamada e `429 budget_exceeded` na 2ª; a chave de limite responde `200`, `200`, `429`, `429`. Nas recusas, o número de itens em `/admin/calls` não muda.
