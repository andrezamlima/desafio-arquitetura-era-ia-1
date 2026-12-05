# 0007. Postgres (`gateway-db`) e bootstrap de chaves (`gateway-init`) como serviços do compose

- Status: aceita
- Data: 2026-12-05
- Nível: solução

## Contexto

O requisito 5 pede chaves do próprio gateway (virtual keys), pelo menos uma com orçamento e uma com limite de requisições ([0006](0006-governanca-chaves-orcamentos-limites.md)), e o critério de aceite exige que `cp .env.example .env && docker compose up -d --build --wait` suba tudo **sem passos manuais**. A restrição do desafio pede um ADR para cada serviço além de `app` e `gateway`.

No LiteLLM Proxy:

- chaves virtuais, gasto acumulado e orçamento são persistidos num banco Postgres (via Prisma). Sem `DATABASE_URL`, `/key/generate` não está disponível e só existe a chave mestra;
- chaves virtuais **não** podem ser declaradas no `config.yaml`: elas são criadas pela API administrativa (`POST /key/generate`), com a chave mestra.

## Opções consideradas

Para persistência:

1. Postgres no compose.
2. Banco externo/gerenciado: viola "nada depende de serviço externo".
3. Sem banco: só chave mestra, sem orçamento por chave. Não atende o requisito.

Para criar as chaves sem passo manual:

1. Serviço one-shot `gateway-init` que espera o gateway ficar pronto, cria ou atualiza as chaves e termina; o `app` só sobe depois que ele termina com sucesso.
2. Entrypoint customizado no próprio container do gateway (sobe o LiteLLM em segundo plano e cria as chaves). Mistura duas responsabilidades e esconde falhas de bootstrap atrás do processo do gateway.
3. Passo manual documentado. Proibido pelo critério de aceite.

## Decisão

- **`gateway-db`** (`postgres:16-alpine`): existe por causa do requisito 5 (orçamento e chaves virtuais). Só o `gateway` o acessa; a senha vem do `.env`. Sem volume nomeado: o estado de gasto vive enquanto o container existir. É um ambiente de avaliação; em produção seria um banco gerenciado com backup.
- **`gateway-init`** (mesma imagem do LiteLLM, que já tem Python, rodando `gateway/bootstrap_keys.py`): existe por causa do requisito 5 somado ao critério "sem passos manuais". É idempotente (cria se não existe, atualiza se existe) e roda a cada `up`. O `app` declara `depends_on: gateway-init: service_completed_successfully`, então nunca sobe com uma chave que ainda não existe. O `gateway-init` recebe só a chave mestra e as chaves virtuais, nunca as chaves dos providers.

## Consequências

- Dois containers a mais. O `gateway-init` aparece como `Exited (0)` em `docker compose ps -a`, e isso é o esperado.
- A subida leva ~30 s (migrações do Prisma na primeira vez).
- Rodar `docker compose up -d gateway-init` de novo reaplica as chaves e zera o gasto das chaves de demonstração.

## Evidência

`docker compose ps -a` depois do `up --wait`: `gateway-db` healthy, `gateway` healthy, `gateway-init` `Exited (0)`, `app` healthy. `docker compose logs gateway-init`: `chave helpdesk-app criada`, `chave demo-budget criada`, `chave demo-rpm criada`.
