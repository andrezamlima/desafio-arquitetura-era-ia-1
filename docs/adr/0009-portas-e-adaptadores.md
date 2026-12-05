# 0009. Portas e adaptadores: um único componente fala com o gateway, montado no ponto de composição

- Status: aceita
- Data: 2026-12-05
- Nível: software

## Contexto

Na `v1-coupled`, cada feature importa `llm` (que conhece os dois SDKs) e `config` (que conhece modelos e chaves). Trocar a forma de chamar um modelo mexe em todas as features. O critério de aceite pede que o código que chama o gateway fique em **um único componente**, que nenhuma feature o importe e que só o ponto de composição dependa dele.

## Opções consideradas

1. Um módulo cliente do gateway importado diretamente pelas features (troca `llm` por `gateway_client`, sem inversão).
2. Portas (`typing.Protocol`) consumidas pelas features e adaptadores concretos montados em `main.py`.
3. Container de injeção de dependência (biblioteca externa). Peso desnecessário para quatro features.

## Decisão

Opção 2.

```
main.py  ──►  adapters.gateway ──► ports ◄── features.*  ──► schemas
   │          adapters.ticket_file ─┘         ▲
   │          adapters.memory_jobs ─┘         │
   └──────────────────────────────────────────┘ (monta e injeta)
```

- **`ports.py`**: `TextGenerator` (`complete`, `stream`), `TicketSource`, `JobRunner`, `JobProgress` e as exceções do contrato (`GenerationUnavailable`, `GenerationInterrupted`).
- **`adapters/gateway.py`**: o **único** componente que importa o SDK `openai` e fala com o gateway. Converte erros do SDK nas exceções da porta. Só `main` o importa.
- **`features/*.py`**: recebem as portas pelo construtor e importam só `ports` e `schemas`. Cada uma define sua capacidade lógica e seu orçamento de latência (`TIMEOUT_S`).
- **`main.py`**: ponto de composição. É o único que lê `os.environ`, monta adaptadores e features e define o contrato HTTP (rotas, SSE, 202/303, mapeamento de `GenerationUnavailable` para `503`).
- **Regra de dependência:** adaptadores dependem da porta que implementam (herança explícita do Protocol); features nunca dependem de adaptadores; ninguém depende de `main`.

## Consequências

- Trocar o gateway (ou o SDK usado para falar com ele) é mudar um arquivo. Trocar a execução assíncrona em memória por fila + worker é escrever outro `JobRunner`.
- As features podem ser testadas com um `TextGenerator` falso, sem rede.
- Há mais arquivos do que na v1 (10 contra 9 componentes, com a execução assíncrona incluída), um custo aceitável para a direção de dependências que a métrica e o critério pedem.

## Evidência

- `grep -rln "openai" app/helpdesk/` → só `adapters/gateway.py`.
- `grep -rn "adapters" app/helpdesk/features/` → vazio.
- `metrics/results/main.csv`: `adapters.gateway` com Ca = 1 (só `main`).
