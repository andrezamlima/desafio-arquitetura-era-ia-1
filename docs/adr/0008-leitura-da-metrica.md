# 0008. Leitura da métrica de acoplamento (Main Sequence) e exceções declaradas

- Status: aceita
- Data: 2026-12-05
- Nível: software

## Contexto

O acoplamento é medido por `metrics/coupling.py` com a régua fixa do requisito 3: componente = módulo `.py` de `app/helpdesk/` (sem `__init__.py`); dependência = import que resolve para outro componente; I = Ce/(Ce+Ca); A = classes que herdam de `typing.Protocol` ou `abc.ABC` / total de classes; D = |A + I − 1|. Zona de dor: A < 0,5, I < 0,5 e D ≥ 0,5. A fórmula aponta onde olhar, mas não distingue um componente concreto **volátil** (problema real) de um concreto **estável por natureza** (falso positivo).

## Opções consideradas

1. Tratar a zona de dor como regra absoluta e reescrever o código até nenhum ponto cair nela (ex.: transformar os schemas em Protocols ou importar algo neles só para mudar o I). É desenhar o código em função da fórmula.
2. Ler cada ponto da zona de dor perguntando "esse componente muda com frequência?" e declarar como exceção só os que não mudam, com justificativa.

## Decisão

Opção 2, com a regra de que **o componente que chama o gateway (`adapters.gateway`) e os componentes das features (`features.*`) nunca podem ser exceção**.

### Exceção declarada: `schemas` (estável por natureza)

Na `main`: Ca = 5, Ce = 0, I = 0,00, A = 0,00, D = 1,00.

`schemas.py` contém só os tipos de valor do **contrato HTTP** do helpdesk (`TicketInput`, `Classification`, `ReplySuggestion`, `OrderData`, `PeriodInput`, `Topic`, `TopicsReport`). O enunciado fixa esse contrato ("as quatro features são fixas no que recebem e no resultado que produzem"). Os schemas só mudam se o contrato mudar, o que é uma decisão de produto e de versionamento de API, não uma consequência de trocar modelo, provider ou modo de execução. Prova: entre a `v1-coupled` e a `main`, passando por gateway, refatoração e três modos de execução, `schemas.py` não teve **nenhuma** linha alterada. Torná-los abstratos não teria sentido: um DTO pydantic com uma interface na frente não ganha nada além do número.

### Leitura dos três pontos de medição

| componente | v1-coupled | v2-decoupled | main | leitura |
|---|---|---|---|---|
| `config` | I 0,00 · A 0 · **D 1,00** | — | — | o concreto mais importado (Ca = 6) era o mais volátil (modelos, chaves, URLs). Eliminado: a configuração é lida só no ponto de composição |
| `llm` | I 0,20 · A 0 · **D 0,80** | — | — | dois SDKs concretos com 4 dependentes. Virou `ports.TextGenerator` (abstrato) + `adapters.gateway` (concreto, 1 dependente) |
| `ports` | — | I 0,00 · **A 1,00** · D 0,00 | I 0,00 · A 0,67 · D 0,33 | o novo centro estável do sistema é abstrato. Na `main`, A cai para 0,67 porque as exceções `GenerationUnavailable`/`GenerationInterrupted` fazem parte do contrato da porta |
| `adapters.*` | — | I 0,50 · D 0,50 | I 0,50 · D 0,50 | concretos e voláteis, mas com 1 dependente só (`main`), e dependentes da porta que implementam |
| `features.*` | I 0,75 · D 0,25 | I 0,67 · D 0,33 | I 0,67 · D 0,33 | dependem só de `ports` e `schemas`; ninguém além de `main` depende delas |
| `main` | I 1,00 · D 0,00 | I 1,00 · D 0,00 | I 1,00 · D 0,00 | ponto de composição: depende de tudo e ninguém depende dele, como deve ser |
| `schemas` | **D 1,00** | **D 1,00** | **D 1,00** | exceção declarada acima |

### Sobre os adaptadores herdarem a porta

`adapters.gateway`, `adapters.ticket_file` e `adapters.memory_jobs` importam `ports` e herdam explicitamente o Protocol que implementam. Isso tira esses componentes da zona de dor, mas não foi feito por isso. Foi feito porque, na inversão de dependência, a seta correta é **adaptador → porta**: o adaptador declara o contrato que cumpre, e o verificador de tipos confere a conformidade. O desvio do briefing original está registrado em `docs/refactoring-plan.md`, seção 4.

## Consequências

- Na `main`, nenhum componente fora de `schemas` está na zona de dor.
- Se `schemas.py` começar a mudar por motivos que não sejam o contrato (por exemplo, acumular lógica), a exceção deixa de valer e este ADR precisa ser revisto.

## Evidência

`metrics/results/v1-coupled.csv`, `v2-decoupled.csv`, `main.csv` e os gráficos `.png`. `git diff v1-coupled main -- app/helpdesk/schemas.py` sai vazio.
