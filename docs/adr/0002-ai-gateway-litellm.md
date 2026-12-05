# 0002. Colocar um AI Gateway self-hosted (LiteLLM Proxy) entre a aplicação e os providers

- Status: aceita
- Data: 2026-12-05
- Nível: solução

## Contexto

Na `v1-coupled`, a aplicação depende de quatro detalhes concretos e voláteis de cada provider: o SDK e o formato da API (`llm.py` tem `call_openai` e `call_anthropic`), o nome do modelo físico (`config.py`), a credencial (`config.py`) e a política de timeout e retry (os padrões dos SDKs, cerca de 10 min de timeout e 2 retries, incompatíveis com os 30 s da borda). O diagnóstico mostrou o efeito:

- trocar `gpt-fake-large` por `gpt-fake-mini` exigiu editar código e reconstruir a imagem;
- com a Anthropic em `error_500`, F2 e F3 devolvem `500` depois de 3 tentativas (as do SDK), sem tentar a OpenAI, que estava saudável;
- com a Anthropic em `timeout`, a F2 termina em `504` da borda aos 30 s.

Pela métrica, `llm` (I = 0,20, D = 0,80) e `config` (I = 0, D = 1,00) estão na zona de dor. O requisito pede um gateway self-hosted no compose, com capacidades lógicas, credenciais fora da aplicação, troca de modelo por configuração, governança e resiliência.

## Opções consideradas

1. **Biblioteca de abstração dentro da aplicação** (ex.: SDK `litellm` como lib). Resolve o formato, mas credenciais, orçamento e troca de modelo continuam no deploy da aplicação.
2. **Gateway próprio** (FastAPI). Controle total, mas exige reimplementar chaves virtuais, orçamento, rate limit, fallback e tradução de formatos.
3. **LiteLLM Proxy self-hosted**, na frente dos dois providers, falando o formato OpenAI com a aplicação.
4. Gateways SaaS: fora de questão, porque o avaliador precisa subir tudo localmente.

## Decisão

Opção 3, na versão `ghcr.io/berriai/litellm:v1.102.1` (a testada pelo provider simulado), como serviço `gateway` do compose, com a configuração versionada em `gateway/config.yaml`.

**Posição:** `edge → app → gateway → provider-fake`. A aplicação só enxerga `http://gateway:4000` e fala um único formato (Chat Completions da OpenAI, pelo SDK `openai` já presente). Quem traduz para o formato Messages da Anthropic é o gateway.

**O que mora no gateway** (configuração, sem código da aplicação):

- capacidades lógicas e mapeamento para modelos físicos ([0003](0003-capacidades-logicas-e-mapeamento.md));
- credenciais dos providers;
- timeout por destino, retry com backoff, fallback técnico e fallback com modelo fraco ([0005](0005-politica-de-fallback.md));
- chaves virtuais, orçamento e limite de requisições ([0006](0006-governanca-chaves-orcamentos-limites.md)).

**O que fica na aplicação:** o timeout total que a feature aceita esperar (o orçamento de latência pertence à feature, não à infraestrutura) e a tradução de "não há resposta" para o contrato HTTP de cada feature ([0004](0004-modo-de-execucao-por-feature.md), [0009](0009-portas-e-adaptadores.md)).

**Retry num lugar só:** o SDK da aplicação roda com `max_retries=0`. Quem repete é o gateway. Retries em dois lugares se multiplicam (2 do SDK × 2 do gateway = 4 tentativas no primário, visível em `/admin/calls`).

## Consequências

- Trocar o modelo de uma capacidade é editar `gateway/config.yaml` e rodar `docker compose restart gateway`, sem rebuild nem restart da aplicação.
- O gateway é um ponto único de falha e mais uma peça para operar. Precisa de banco para chaves virtuais e orçamento ([0007](0007-servicos-de-suporte-do-gateway.md)).
- A aplicação passa a depender do formato OpenAI do gateway, um contrato estável e de fato padrão de mercado, e não mais de dois SDKs.
- Limitação encontrada no LiteLLM: o fallback no meio do stream só acontece antes do primeiro trecho de conteúdo. Depois que o texto começou a sair, o erro chega à aplicação, que o converte no evento `error` do SSE ([0004](0004-modo-de-execucao-por-feature.md)). É o comportamento desejado: emendar o texto de outro modelo no meio da frase seria pior.

## Evidência

- `docker compose config` mostra o serviço `gateway` com `env_file: .env` (chaves dos providers) e o serviço `app` só com `GATEWAY_URL` e `GATEWAY_KEY`.
- `/admin/calls` registra as chamadas com o modelo físico configurado no gateway, embora a aplicação só envie nomes lógicos (`helpdesk-*`).
