# 0005. Timeout, retry e fallback no gateway; modelo fraco decidido por feature

- Status: aceita
- Data: 2026-12-05
- Nível: solução

## Contexto

Na `v1-coupled` não há timeout nem retry configurados, então valem os padrões dos SDKs `openai` e `anthropic`: **600 s de timeout e 2 retries**. Diagnóstico:

- Anthropic em `error_500`: F2 e F3 devolvem `500`, com 3 chamadas no provider (1 + 2 retries do SDK), sem tentar a OpenAI, que estava saudável;
- Anthropic em `timeout`: F2 termina em `504` da borda aos 30 s, e o SDK continuaria esperando 600 s por tentativa;
- metade do helpdesk parou junto com um provider.

Para decidir onde o modelo fraco é aceitável, cada tarefa foi chamada direto no provider simulado nos dois tamanhos (script de comparação na Fase 0 do diagnóstico):

| tarefa | amostra | `mini` diverge do `large` | natureza da diferença |
|---|---|---|---|
| `classify` | 300 tickets | **0 / 300 (0%)** | nenhuma |
| `extract` | 300 tickets | **90 / 300 (30%)** | troca o número do pedido pelo da **nota fiscal** (TK-00002: `#530720` no lugar de `#605065`; TK-00015: `#197527` no lugar de `#972600`) e perde o produto (TK-00007: `null` no lugar de `"notebook 14 polegadas"`) |
| `topics` | 5 lotes de 150 | 0 / 5 | nenhuma (mesmos temas e contagens) |
| `suggest` | TK-00002 | texto diferente | mesmo conteúdo, **menos da metade do tamanho** (1.099 contra 2.451 caracteres; menos repetições do "Reforçando o ponto…") |

Fatos do contrato que pesam: F2 é lida e **editada por um atendente** antes de ir ao cliente; F3 é um painel interno de tendência; **F4 alimenta uma automação de troca sem revisão humana**, em que um campo errado gera uma troca errada (frete, estoque, cliente).

## Opções consideradas

1. Retry e fallback na aplicação (código por feature).
2. Retry e fallback no gateway (configuração), com a aplicação sem retries.
3. Os dois (retries em camadas).

Para o modelo fraco, por feature: responder com `mini` **ou** falhar explicitamente.

## Decisão

**Opção 2: tudo mora no gateway** (`gateway/config.yaml`, `router_settings`). A aplicação roda o SDK com `max_retries=0` (`adapters/gateway.py`). Retries em duas camadas se multiplicam: na primeira medição deste projeto, com o SDK no padrão, a F4 sem `large` gerou **3 cadeias completas** (12 chamadas) antes de devolver `500`.

| mecanismo | onde | valor |
|---|---|---|
| timeout por destino | gateway (`litellm_params.timeout` / `stream_timeout`) | F1/F4: 4 s · F2: 3 s até o primeiro byte · F3: 20 s por lote |
| retry | gateway (`retry_policy`) | **1 retry** (2 tentativas por destino) em `5xx` e `429`, com backoff exponencial do LiteLLM (0,5 s × 2ⁿ + jitter, respeitando `Retry-After`); **0 retry** em timeout (um destino travado não merece mais 4 s); 0 em `400`/`401` |
| fallback técnico | gateway (`fallbacks`) | primário → `large` equivalente no **outro provider**, para as 4 capacidades |
| fallback com modelo fraco | gateway (`fallbacks`) | `gpt-fake-mini` para F1, F2 e F3; **nenhum** para F4 |
| timeout total da feature | aplicação (`TIMEOUT_S` de cada feature) | 12 s (F1, F4, F2 até o primeiro trecho); prazo de 55 s para a tarefa da F3 |
| tradução de "sem modelo" | aplicação (`main.py`) | `503` + `Retry-After` (sync); `event: error` (SSE após o primeiro trecho); `failed` + `reason` (F3) |
| cooldown / circuit breaker | desligado (`disable_cooldowns: true`) | fora do escopo; cada requisição tenta o primário de novo, o que mantém o `/admin/calls` previsível |

**Máximo de tentativas por destino: 2** (primário, fallback técnico e modelo fraco). Pior caso por requisição: 6 chamadas em F1/F2/F3 e 4 em F4.

### Modelo fraco, por feature

- **F1 Classificar: aceita `mini`.** Evidência: 0 divergências em 300 tickets. Classificação errada também seria barata de corrigir (é triagem, e o atendente vê o ticket). Uma resposta pior é melhor que deixar o cliente sem confirmação.
- **F2 Sugerir resposta: aceita `mini`.** Evidência: o texto do `mini` é coerente e só mais curto. Há um humano no circuito que lê e edita antes de enviar. Para o atendente, uma sugestão curta é melhor que tela vazia.
- **F3 Relatório: aceita `mini`.** Evidência: mesmos temas e contagens em 5 de 5 lotes. É um painel interno de tendência, e um relatório atrasado por indisponibilidade é pior que um relatório de modelo menor.
- **F4 Extrair dados: NÃO aceita `mini`, falha explicitamente com `503`.** Evidência: 30% de respostas erradas, e o erro típico é o pior possível: um número de pedido **válido no formato** (`#530720`) mas de outro documento, que passa pela validação `^#\d{6}$` e dispara uma troca errada sem revisão humana. Uma resposta pior aqui **não** é melhor que nenhuma: a automação pode tentar de novo depois (`Retry-After: 30`), a troca errada não tem volta.

## Consequências

- Uma instabilidade de um provider não derruba mais metade do helpdesk: todas as capacidades passam para o `large` do outro.
- Sem nenhum `large`, F1/F2/F3 seguem com qualidade menor e custo menor. F4 para, de propósito, e a automação precisa tratar `503`.
- O tempo de fallback depende do tipo de falha: `5xx` leva ~1 s até o backup (2 tentativas + backoff); travamento leva o timeout do destino (4 s em F1/F4).
- Sem cooldown, um provider fora continua recebendo 2 tentativas por requisição. Um circuit breaker pouparia isso, mas está fora do escopo.

## Evidência

`pytest tests/acceptance/test_resilience.py` (14 testes). Medições pela borda:

| cenário | resultado | `/admin/calls` |
|---|---|---|
| OpenAI em `error_500`, F1 | 200 em 4,2 s | `gpt-fake-large` 500, `gpt-fake-large` 500, `claude-fake-large` 200 |
| OpenAI em `timeout`, F1 | 200 em 5,4 s | `gpt-fake-large` (504 após 300 s, abandonada aos 4 s), `claude-fake-large` 200 |
| OpenAI em `error_429`, F1 | 200 em 6,0 s | `gpt-fake-large` 429 ×2 (com o `Retry-After: 2` respeitado), `claude-fake-large` 200 |
| os dois `large` em `error_500`, F1 | 200 em 5,0 s | 2× `gpt-fake-large` 500, 2× `claude-fake-large` 500, `gpt-fake-mini` 200 |
| os dois `large` em `error_500`, F4 | **503** | 2× `gpt-fake-large` 500, 2× `claude-fake-large` 500, **nenhum `mini`** |
| Anthropic em `midstream_error`, F2 | 200 + trechos + `event: error` | `claude-fake-large` stream, status 500 depois de ~1/4 do texto |
