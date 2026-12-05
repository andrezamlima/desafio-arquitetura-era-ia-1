# Helpdesk com IA: da integração frágil à arquitetura resiliente

Entrega do desafio [Da integração frágil à arquitetura resiliente](https://github.com/devfullcycle/desafio-arquitetura-era-ia-1): o enunciado completo está no repositório base.

| marco | o que é |
|---|---|
| tag `v1-coupled` | a aplicação como foi recebida (`app/` idêntico ao repositório base) + a suíte de caracterização |
| tag `v2-decoupled` | a aplicação refatorada, chamando os modelos só pelo gateway, com o mesmo comportamento externo |
| branch `main` | a versão final: governança e resiliência no gateway e o modo de execução de cada feature decidido |

## Visão geral

A aplicação deixou de conhecer providers, modelos físicos e chaves. Cada feature pede uma **capacidade lógica** (`helpdesk-classify`, `helpdesk-reply`, `helpdesk-topics`, `helpdesk-extract`) a um **AI Gateway self-hosted (LiteLLM Proxy)**, com uma chave virtual do próprio gateway. Quem decide o modelo físico, guarda as credenciais, aplica orçamento e limite de requisições e faz timeout, retry e fallback é o gateway, por configuração (`gateway/config.yaml`). Dentro de `app/`, um único componente (`adapters.gateway`) fala com o gateway. As features dependem só de portas (`ports.py`) e são montadas no ponto de composição (`main.py`). Cada feature roda no modo que o contrato pede: **F1 e F4 síncronas** com timeout explícito, **F2 em streaming SSE** e **F3 em Asynchronous Request-Reply** (`202` → status → `303`).

**Quando um provider cai**, o gateway tenta o primário no máximo 2 vezes (com backoff) e passa para o modelo `large` equivalente do outro provider: as quatro features continuam respondendo, com a mesma qualidade. **Se os dois `large` caírem**, F1, F2 e F3 respondem com o `gpt-fake-mini` (qualidade menor, mas aceitável para triagem, rascunho revisado por humano e painel interno), enquanto **F4 falha explicitamente com `503`**: o `mini` erra o número do pedido em 30% dos tickets, e a extração alimenta uma automação de troca sem revisão humana. Nenhuma requisição chega aos 30 s da borda: as síncronas terminam em até 15 s, o stream envia bytes desde o primeiro segundo e o relatório libera a conexão em menos de 1 s, chegando a `failed` com motivo em até 60 s se não puder terminar.

```
cliente ─► edge (nginx, :8000) ─► app (FastAPI) ─► gateway (LiteLLM, :4000) ─► provider-fake (:8090)
                                                     │  ▲                          openai / anthropic
                                          gateway-db ┘  └ gateway-init (cria as chaves e termina)
```

## Diagnóstico da v1

Ambiente: `cp .env.example .env && docker compose up -d --build --wait` no commit da tag `v1-coupled`. Comandos executados pela borda (`localhost:8000`); o registro do provider foi lido com `curl -s "localhost:8090/admin/calls?last=50"` e zerado com `curl -s -X POST localhost:8090/admin/reset` antes de cada cenário.

### Dor 1: o relatório do mês nunca chega (e continua custando depois do 504)

```bash
curl -s -o /dev/null -w "%{http_code} %{time_total}s\n" -X POST localhost:8000/reports/topics \
  -H "Content-Type: application/json" -d '{"start": "2026-08-01", "end": "2026-08-31"}'
# acompanhar depois do 504:
curl -s "localhost:8090/admin/calls?last=5000" | grep -o '"task":"topics"' | wc -l
```

**Observado:** `504 Gateway Time-out` do nginx em **30,3 s**. Até o 504 o provider tinha 4 chamadas `topics`; 30, 60, 90 e 120 s **depois** do 504 eram 7, 10, 13 e 16. A aplicação continuou até completar os **34 lotes** (`claude-fake-large`, ~9,8 s cada), terminando 5 min 23 s depois do pedido: 222.114 tokens de entrada e 12.162 de saída, **~US$ 0,85 pagos por um relatório que ninguém recebeu**.

**Causa no código:**

- `app/helpdesk/report.py`, linhas 15–18: um laço **síncrono** chama o modelo para cada lote de 150 tickets, um depois do outro (34 × ~10 s ≈ 5 min 40 s);
- `app/helpdesk/main.py`, linhas 30–32: a rota devolve o relatório no corpo da própria requisição;
- `edge/nginx.conf`: `proxy_read_timeout 30s`, o timeout mais curto da cadeia vence;
- nada cancela o trabalho quando a borda desiste: a thread do FastAPI segue chamando o provider.

### Dor 2: o atendente olha 15 segundos para uma tela parada

```bash
curl -s -o /dev/null -w "primeiro byte %{time_starttransfer}s, total %{time_total}s, %{content_type}\n" \
  -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

**Observado:** `200`, `application/json`, **primeiro byte em 16,2 s = tempo total de 16,2 s**. Nada aparece antes do texto inteiro. `/admin/calls`: `anthropic / claude-fake-large / suggest / stream: false / 200 / 15.951 ms`. O modelo começa a gerar em 0,8 s, mas a aplicação espera os ~600 tokens.

**Causa no código:** `app/helpdesk/llm.py`, linhas 20–26 (`messages.create` sem `stream`) e `app/helpdesk/suggestion.py`, linha 6, que devolve a sugestão inteira num JSON (`main.py`, linhas 20–22).

### Dor 3: com um provider fora do ar ou travado, metade do helpdesk para

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "anthropic", "mode": "error_500"}'
# chamar as 4 features (F3 com um dia: {"start": "2026-08-01", "end": "2026-08-01"})
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "anthropic", "mode": "timeout"}'
# chamar a F2 de novo
```

**Observado:**

| cenário | F1 | F2 | F3 (1 dia) | F4 | `/admin/calls` |
|---|---|---|---|---|---|
| Anthropic `error_500` | 200 (1,4 s) | **500** (1,6 s) | **500** (1,7 s) | 200 (1,3 s) | 3× `claude-fake-large suggest 500`, 3× `claude-fake-large topics 500`: 1 tentativa + 2 retries do SDK, nenhuma tentativa na OpenAI |
| Anthropic `timeout` | — | **504 da borda** (30,3 s) | — | — | `claude-fake-large suggest`, `status 504`, `duration_ms: null`: a chamada continua pendurada depois do 504 |
| OpenAI `error_500` | **500** (1,8 s) | — | — | — | 3× `gpt-fake-large classify 500` |

**Causa no código:**

- `app/helpdesk/llm.py`, linhas 8–9: os clientes `OpenAI(...)` e `Anthropic(...)` são criados **sem `timeout` e sem `max_retries`**, então valem os padrões dos SDKs: **600 s de timeout e 2 retries** em `429`/`5xx`/conexão. Isso é 20 vezes a paciência da borda;
- `app/helpdesk/config.py`, linhas 9–13: cada feature está presa a um único provider (F1/F4 na OpenAI, F2/F3 na Anthropic), sem destino alternativo, embora os `large` dos dois sejam equivalentes.

### Dor 4: trocar o modelo exige mudar código e reconstruir

```bash
# 1. editar app/helpdesk/config.py: CLASSIFICATION_MODEL = "gpt-fake-mini"
docker compose restart app            # sem rebuild
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-1", "text": "pedido atrasado"}'
docker compose up -d --build --wait app   # com rebuild
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-1", "text": "pedido atrasado"}'
# 3. git checkout -- app/helpdesk/config.py && docker compose up -d --build --wait app
```

**Observado:** depois do `restart` sem rebuild, `/admin/calls` ainda mostra `gpt-fake-large`: o código está gravado na imagem. Só depois do **rebuild (11,1 s) e da recriação do container** a chamada aparece como `gpt-fake-mini`. A alteração foi desfeita antes da tag (`app/` na tag é idêntico ao do repositório base).

**Causa no código:** `app/helpdesk/config.py`, linhas 10–13 (nomes de modelos físicos como constantes) e `app/Dockerfile` (`COPY helpdesk ./helpdesk`): configuração de infraestrutura empacotada junto com o código da aplicação.

### Reconhecimento: `large` × `mini` (base do ADR de fallback)

Cada tarefa chamada direto no provider simulado nos dois tamanhos:

| tarefa | amostra | `mini` diferente do `large` |
|---|---|---|
| `classify` | 300 tickets | 0 (0%) |
| `extract` | 300 tickets | **90 (30%)**: pega o número da nota fiscal no lugar do pedido, perde o produto |
| `topics` | 5 lotes de 150 | 0 |
| `suggest` | 1 ticket | mesmo conteúdo, menos da metade do tamanho (1.099 contra 2.451 caracteres) |

## Como rodar

Pré-requisitos: Docker com Compose v2 e Python 3.11+ (para testes e métrica, que rodam no host contra o compose).

```bash
# subir (aplicação, gateway, banco do gateway, provider simulado e borda)
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health

# testes (no host)
pip install -r tests/requirements.txt
python -m pytest tests/characterization -q     # caracterização (~40 s)
python -m pytest tests/acceptance -q           # critérios de aceite da main: experiência, fallback, governança (~3 min)

# métrica de acoplamento
pip install -r metrics/requirements.txt
python metrics/coupling.py app/helpdesk main   # grava metrics/results/main.csv e main.png
# medir uma tag com o script da main:
git worktree add ../v1 v1-coupled
python metrics/coupling.py ../v1/app/helpdesk v1-coupled
git worktree add ../v2 v2-decoupled
python metrics/coupling.py ../v2/app/helpdesk v2-decoupled
```

- `tests/characterization/`: o mesmo arquivo nas tags `v1-coupled` e `v2-decoupled` (`git diff v1-coupled v2-decoupled -- tests/characterization/` vazio), onde passa com 13 testes. Na `main` ela foi **atualizada para o contrato novo** de F2 (SSE) e F3 (202/303), fixando as mesmas saídas (mesmo golden).
- `tests/acceptance/`: só na `main`. Provoca as falhas pelo `/admin` do provider e confere `/admin/calls`. Antes de cada teste o provider é zerado (`/admin/reset`).
- Variáveis opcionais dos testes: `HELPDESK_URL` (padrão `http://localhost:8000`), `PROVIDER_URL` (`http://localhost:8090`), `GATEWAY_PUBLIC_URL` (`http://localhost:4000`).

## Métrica

Régua do requisito 3, implementada em [`metrics/coupling.py`](metrics/coupling.py) (análise de AST; imports relativos e absolutos; `Protocol`/`ABC` como abstratas). Resultados em [`metrics/results/`](metrics/results/).

| v1-coupled | v2-decoupled | main |
|---|---|---|
| ![v1](metrics/results/v1-coupled.png) | ![v2](metrics/results/v2-decoupled.png) | ![main](metrics/results/main.png) |

**Leitura:**

- **v1-coupled:** tudo tem A = 0. Três pontos na zona de dor: `config` (Ca 6, D 1,00), `llm` (Ca 4, D 0,80) e `schemas` (Ca 5, D 1,00). Os dois primeiros são exatamente onde moram as dores do diagnóstico: o que todo mundo importa (modelo físico, chave, SDK) é também o que mais muda.
- **v2-decoupled:** `config` e `llm` **saíram do gráfico**. A configuração passou a ser lida só no ponto de composição, e a chamada ao modelo virou a porta `ports.TextGenerator` (A = 1,00, D = 0,00, sobre a Main Sequence) mais o adaptador `adapters.gateway` (Ca = 1, só `main`). O componente mais importado do sistema passou a ser abstrato. As features foram de I 0,75 para 0,67: dependem só de `ports` e `schemas`.
- **main:** entram `adapters.memory_jobs` (execução assíncrona, atrás da porta `JobRunner`) e as exceções do contrato da porta. `ports` vai para A = 0,67, D = 0,33, ainda longe da zona. **Nenhum componente na zona de dor além de `schemas`.**

**Exceção declarada** ([ADR 0008](docs/adr/0008-leitura-da-metrica.md)): `schemas`, estável por natureza. São os tipos do contrato HTTP fixado pelo enunciado, sem nenhuma linha alterada da v1 até a `main`.

**Componente que chama o gateway:** `adapters.gateway` ([`app/helpdesk/adapters/gateway.py`](app/helpdesk/adapters/gateway.py)). É o único que importa o SDK `openai`; nenhuma feature o importa, e só `main` depende dele (Ca = 1).

## Tabela de capacidades

Configuração em [`gateway/config.yaml`](gateway/config.yaml). Decisões em [0003](docs/adr/0003-capacidades-logicas-e-mapeamento.md) e [0005](docs/adr/0005-politica-de-fallback.md).

| capacidade lógica | feature | modelo primário | fallback técnico | política com modelo fraco | máx. tentativas por destino | timeout por destino |
|---|---|---|---|---|---|---|
| `helpdesk-classify` | F1 Classificar | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | **aceita** `openai/gpt-fake-mini` | primário 2 · técnico 2 · fraco 2 | 4 s |
| `helpdesk-reply` | F2 Sugerir resposta | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | **aceita** `openai/gpt-fake-mini` | primário 2 · técnico 2 · fraco 2 | 3 s até o 1º byte |
| `helpdesk-topics` | F3 Relatório | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | **aceita** `openai/gpt-fake-mini` | primário 2 · técnico 2 · fraco 2 | 20 s por lote |
| `helpdesk-extract` | F4 Extrair | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | **recusa**: falha explícita | primário 2 · técnico 2 | 4 s |

- **2 tentativas = 1 + 1 retry**, só em erro transitório (`5xx`, `429`), com backoff exponencial (0,5 s × 2ⁿ + jitter; respeita `Retry-After`). **Timeout não é repetido** no mesmo destino: vai direto ao próximo. `400`/`401` não são repetidos.
- Retry só no gateway: a aplicação usa o SDK com `max_retries=0`.
- Além do timeout por destino, cada feature tem o próprio limite: 12 s (F1, F4 e F2 até o primeiro trecho) e 55 s de prazo para a tarefa da F3.

## Tabela de fallback

O que acontece **sem nenhum modelo `large` disponível** (os dois em falha):

| feature | resposta | status |
|---|---|---|
| F1 Classificar | classificação gerada pelo `gpt-fake-mini` (idêntica ao `large` em 300/300 tickets medidos) | `200` |
| F2 Sugerir resposta | stream da sugestão gerada pelo `gpt-fake-mini` (mais curta), terminando em `event: end` | `200` `text/event-stream` |
| F3 Relatório | relatório completo gerado pelo `gpt-fake-mini` (mesmos temas nos lotes medidos) | `202` → status → `303` → `200` |
| F4 Extrair | **falha explícita**, sem chamar o `mini`: `{"detail": "Serviço de IA indisponível para esta operação. Tente novamente em instantes.", "capability": "helpdesk-extract", "reason": "gateway respondeu 500"}` + `Retry-After: 30` | `503` |

Se **nenhum modelo** responder (os dois providers inteiros fora): F1 e F4 → `503` no mesmo formato acima; F2 → `503` antes de abrir o stream (ou `event: error` se o texto já tinha começado); F3 → `200 {"state": "failed", "reason": "lote N/34: nenhum modelo disponível (...)"}` em até 60 s.

## Fluxos

Decisões e perguntas da árvore em [ADR 0004](docs/adr/0004-modo-de-execucao-por-feature.md). Sempre pela borda.

### F1 Classificar ticket: síncrono (até 3 s; timeout de 12 s)

```bash
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 {"ticket_id":"TK-00042","category":"delivery","priority":"high"}
```

### F2 Sugerir resposta: streaming SSE (primeiro trecho em ~1 s)

```bash
curl -N -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 Content-Type: text/event-stream
# data: {"chunk": "Olá!"}
# data: {"chunk": " Sinto"}
# ...
# event: end
# data: {"ticket_id": "TK-00042"}
```

Concatenar os `chunk` na ordem dá o texto completo. Falha no meio do stream: `event: error` + `data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida"}`, e o stream termina. Se nenhum modelo responder antes do primeiro trecho, a resposta é `503` JSON (formato da tabela de fallback).

### F3 Relatório de temas: Asynchronous Request-Reply

```bash
# 1. pedir (responde em < 1 s)
curl -si -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
# HTTP/1.1 202 Accepted
# Location: /reports/topics/status/<id>
# Retry-After: 5
# {"id":"<id>","state":"pending","status":"/reports/topics/status/<id>"}

# 2. consultar o status a cada Retry-After segundos
curl -si localhost:8000/reports/topics/status/<id>
# 200 {"state":"running","progress":"1800/5000"}
# ... quando termina:
# 303 See Other   Location: /reports/topics/<id>
# ... ou, se não puder terminar (em até 60 s):
# 200 {"state":"failed","progress":"0/5000","reason":"lote 3/34: nenhum modelo disponível (gateway respondeu 500)"}

# 3. obter o resultado (ou seguir o 303 direto com -L no passo 2)
curl -s localhost:8000/reports/topics/<id>
# 200 {"start":"2026-08-01","end":"2026-08-31","total_tickets":5000,"topics":[...]}
```

Campos além dos Contratos sugeridos: o corpo do `202` traz `id`, `state` e `status` (a mesma URL do `Location`) por conveniência; `progress` conta tickets processados; `GET /reports/topics/<id>` antes do fim responde `409`, e um id desconhecido responde `404`. O mês inteiro fica pronto em ~20–30 s (34 lotes, 17 em paralelo).

### F4 Extrair dados do pedido: síncrono (timeout de 12 s)

```bash
curl -s -X POST localhost:8000/tickets/extraction -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 {"ticket_id":"TK-00042","order_number":"#481516","product":null}
```

## Troca de modelo

Arquivo: **`gateway/config.yaml`**. Altere o campo `model` do destino desejado. Exemplo: classificação com o modelo barato no primário.

```yaml
  - model_name: helpdesk-classify
    litellm_params:
      model: openai/gpt-fake-mini        # era openai/gpt-fake-large
```

Para trocar de provider, mude também `api_base` e `api_key` para os do outro provider (os dois pares aparecem nos outros destinos do arquivo) e ajuste `input_cost_per_token`/`output_cost_per_token` (preços no README do provider), para o orçamento continuar correto.

Aplicar e conferir (só o gateway reinicia; a aplicação não é reconstruída nem reiniciada):

```bash
docker inspect -f '{{.State.StartedAt}}' $(docker compose ps -q app)      # anote
docker compose restart gateway
until curl -sf localhost:4000/health/readiness > /dev/null; do sleep 1; done
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-1", "text": "pedido atrasado"}'
curl -s "localhost:8090/admin/calls?last=1"                                # "model":"gpt-fake-mini"
docker inspect -f '{{.State.StartedAt}}' $(docker compose ps -q app)      # o mesmo de antes
```

## Roteiro de governança

Chaves criadas automaticamente pelo `gateway-init` ([ADR 0006](docs/adr/0006-governanca-chaves-orcamentos-limites.md)): `sk-demo-budget-0001` (orçamento de US$ 0,0001; uma classificação custa ~US$ 0,00014) e `sk-demo-rpm-0001` (2 requisições por minuto). As requisições vão direto ao gateway (`localhost:4000`), que é quem recusa.

```bash
# 0. reaplicar as chaves (zera o gasto das chaves de demonstração) e zerar o registro do provider
docker compose run --rm gateway-init
curl -s -X POST localhost:8090/admin/reset

BODY='{"model": "helpdesk-classify", "messages": [{"role": "user", "content": "TASK: classify\nPedido atrasado"}]}'

# 1. orçamento: a 1ª passa e consome mais que o orçamento; a 2ª é recusada pelo gateway
for i in 1 2; do curl -s -o /dev/null -w "orcamento #$i -> %{http_code}\n" localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer sk-demo-budget-0001" -H "Content-Type: application/json" -d "$BODY"; done
# orcamento #1 -> 200
# orcamento #2 -> 429     {"error":{"message":"Budget has been exceeded! ...","type":"budget_exceeded",...}}
curl -s "localhost:8090/admin/calls?last=100" | grep -o '"id"' | wc -l     # 1: a recusada não chegou ao provider

# 2. limite de requisições: 2 por minuto
for i in 1 2 3; do curl -s -o /dev/null -w "limite #$i -> %{http_code}\n" localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer sk-demo-rpm-0001" -H "Content-Type: application/json" -d "$BODY"; done
# limite #1 -> 200
# limite #2 -> 200
# limite #3 -> 429        {"error":{"message":"Rate limit exceeded for api_key: ... Limit type: requests. Current limit: 2", ...}}
curl -s "localhost:8090/admin/calls?last=100" | grep -o '"id"' | wc -l     # 3: só as 2 aceitas chegaram
```

Para repetir o passo 2, espere 1 minuto (a janela do limite). O gasto de qualquer chave pode ser consultado com a chave mestra: `curl -s "localhost:4000/key/info?key=sk-helpdesk-app-0001" -H "Authorization: Bearer sk-gateway-master-0001"`.

## Mapa de decisões

| ADR | nível | resumo |
|---|---|---|
| [0001](docs/adr/0001-politica-de-providers-e-teto-de-gasto.md) | corporativa | Só OpenAI e Anthropic, acessados exclusivamente por um gateway que guarda as credenciais; teto de US$ 50/30 dias para o helpdesk |
| [0002](docs/adr/0002-ai-gateway-litellm.md) | solução | LiteLLM Proxy self-hosted entre `app` e providers; app fala só o formato OpenAI com o gateway |
| [0003](docs/adr/0003-capacidades-logicas-e-mapeamento.md) | solução | Um nome lógico por capacidade de negócio; primário, backup e economy mapeados no gateway |
| [0004](docs/adr/0004-modo-de-execucao-por-feature.md) | solução | F1 e F4 síncronas com timeout; F2 em streaming SSE; F3 em Asynchronous Request-Reply no próprio processo |
| [0005](docs/adr/0005-politica-de-fallback.md) | solução | Timeout, retry (2 tentativas/destino) e fallback no gateway; `mini` aceito em F1/F2/F3, recusado em F4 (30% de erro) |
| [0006](docs/adr/0006-governanca-chaves-orcamentos-limites.md) | solução | Chaves virtuais com orçamento, limite de requisições e acesso só às capacidades públicas; preços declarados |
| [0007](docs/adr/0007-servicos-de-suporte-do-gateway.md) | solução | `gateway-db` (Postgres) e `gateway-init` (bootstrap das chaves) justificados pelo requisito 5 e pelo "sem passo manual" |
| [0008](docs/adr/0008-leitura-da-metrica.md) | software | Leitura da Main Sequence nas três versões; `schemas` declarado estável por natureza |
| [0009](docs/adr/0009-portas-e-adaptadores.md) | software | Portas e adaptadores: `adapters.gateway` é o único que chama o gateway; só `main` o monta |

Plano de refatoração, piloto, revisão e handoff para o agente: [`docs/refactoring-plan.md`](docs/refactoring-plan.md).

## Estrutura

```
app/helpdesk/            main.py (composição + HTTP), ports.py, schemas.py, adapters/, features/
gateway/                 config.yaml (capacidades, preços, retry, fallback), bootstrap_keys.py (chaves)
tests/characterization/  suíte de caracterização (golden em golden/)
tests/acceptance/        critérios de aceite da main (experiência, resiliência, governança)
metrics/                 coupling.py + results/ (CSV e gráfico das três versões)
docs/                    refactoring-plan.md e adr/
compose.yaml             provider-fake, edge, gateway, gateway-db, gateway-init, app
```
