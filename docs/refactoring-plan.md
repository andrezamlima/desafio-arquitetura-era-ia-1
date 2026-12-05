# Plano de refatoração: de `v1-coupled` para `v2-decoupled`

Este documento é vivo: a seção 1 é o plano original, escrito antes de tocar no código. As seções seguintes registram o piloto, a revisão do plano que ele provocou, a execução com o agente e a medição final.

## 0. Ponto de partida medido (`v1-coupled`)

`python metrics/coupling.py <checkout-v1>/app/helpdesk v1-coupled` → [`metrics/results/v1-coupled.csv`](../metrics/results/v1-coupled.csv)

| componente | Ca | Ce | I | A | D | zona de dor? |
|---|---|---|---|---|---|---|
| classification | 1 | 3 | 0.75 | 0.00 | 0.25 | não |
| config | 6 | 0 | 0.00 | 0.00 | 1.00 | **sim** |
| extraction | 1 | 3 | 0.75 | 0.00 | 0.25 | não |
| llm | 4 | 1 | 0.20 | 0.00 | 0.80 | **sim** |
| main | 0 | 5 | 1.00 | 0.00 | 0.00 | não |
| report | 1 | 4 | 0.80 | 0.00 | 0.20 | não |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 | **sim** |
| suggestion | 1 | 3 | 0.75 | 0.00 | 0.25 | não |
| tickets | 1 | 1 | 0.50 | 0.00 | 0.50 | não (I = 0,5) |

Leitura: o sistema não tem nenhuma abstração (A = 0 em tudo). As dores do diagnóstico moram exatamente nos dois componentes concretos mais importados: `config` (nome de modelo físico, chave e URL de provider) e `llm` (SDKs dos dois providers). Todo mundo depende deles, e eles são justamente o que mais muda (trocar modelo, trocar provider, trocar SDK). É a definição de zona de dor: concreto, estável por dependência e volátil por natureza.

## 1. Plano original (antes do piloto)

### Componentes-alvo e estratégia

| componente | problema | estratégia |
|---|---|---|
| `llm` | concreto, Ca = 4, conhece dois SDKs e dois formatos de API | **inverter a dependência**: criar `ports.py` com um `typing.Protocol` (`TextGenerator`) que as features usam; a implementação concreta vai para `adapters/gateway.py`, que fala só com o gateway (formato OpenAI, nome lógico, chave do gateway). `llm.py` deixa de existir. |
| `config` | concreto, Ca = 6, guarda modelos físicos e chaves | **reduzir o conteúdo**: sem chaves de provider nem modelos físicos; passa a ler do ambiente a URL e a chave do gateway e a declarar os nomes lógicos das capacidades. |
| features (`classification`, `suggestion`, `extraction`, `report`) | dependem de `llm` e `config` concretos | **compor em vez de importar**: recebem o `TextGenerator` por parâmetro, montado em `main.py`. |
| `tickets` | leitura de arquivo acoplada a `config` | **inverter a dependência**: porta `TicketSource` em `ports.py`; leitura do JSONL vira `adapters/ticket_file.py`. |
| `schemas` | concreto, Ca = 5 | nenhuma: são tipos de valor do contrato HTTP, mudam só quando o contrato muda. Candidato a exceção declarada no ADR da métrica. |

### Critério de pronto (juiz: métrica + testes)

1. `pytest tests/characterization` passa **sem alteração** na suíte (mesmo arquivo da tag `v1-coupled`).
2. Nenhum componente na zona de dor (A < 0,5, I < 0,5 e D ≥ 0,5), exceto os declarados como estáveis por natureza no ADR da métrica. O adaptador do gateway e as features não podem ser exceção.
3. O código que chama o gateway fica num único componente (`adapters.gateway`) e só o ponto de composição (`main`) o importa.
4. `grep -rE "gpt-fake|claude-fake" app/` e `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` não retornam nada.
5. `/admin/calls` mostra os mesmos modelos `large` da v1 atrás de cada capacidade.

### Piloto

Componente escolhido: `classification`. É a feature mais simples (síncrona, saída curta) e exercita o caminho inteiro: porta, adaptador do gateway, nome lógico e injeção pelo `main`. Se o desenho não funcionar nela, não funciona nas outras.

## 2. Piloto: `classification`

O que foi feito, seguindo o plano original:

- `ports.py` com `TextGenerator(Protocol)`: `complete(capability, task, content) -> str`;
- `adapters/gateway.py` com `GatewayTextGenerator`, usando o SDK `openai` contra o LiteLLM (`base_url` e chave lidos de `config`);
- `config.py` ganhou `GATEWAY_URL`, `GATEWAY_KEY` e `CLASSIFICATION_CAPABILITY = "helpdesk-classify"` e perdeu `CLASSIFICATION_MODEL`;
- `classification.classify(ticket, generator)` passou a receber a porta, injetada por `main.py`;
- gateway LiteLLM no compose com as 4 capacidades lógicas apontando para os mesmos modelos `large` da v1.

Resultado dos juízes:

- Testes: `pytest tests/characterization` → **13 passed** (suíte sem alteração). `/admin/calls` mostra `openai / gpt-fake-large / classify` chegando via gateway.
- Métrica, antes e depois do piloto (só os componentes afetados):

| componente | antes (v1) Ca/Ce/I/A/D | depois do piloto Ca/Ce/I/A/D | leitura |
|---|---|---|---|
| `classification` | 1 / 3 / 0.75 / 0.00 / 0.25 | 1 / **4** / 0.80 / 0.00 / 0.20 | passou a depender da porta, mas **continua** importando `llm` (por `parse_json`) e `config` (pelo nome da capacidade) |
| `config` | 6 / 0 / 0.00 / 0.00 / 1.00 | **7** / 0 / 0.00 / 0.00 / 1.00 | **piorou**: agora o adaptador também depende dele |
| `llm` | 4 / 1 / 0.20 / 0.00 / 0.80 | 4 / 1 / 0.20 / 0.00 / 0.80 | inalterado: o piloto não tirou nenhum dependente dele |
| `ports` | — | 1 / 0 / 0.00 / **1.00** / 0.00 | nasce sobre a Main Sequence |
| `adapters.gateway` | — | 1 / 1 / 0.50 / 0.00 / 0.50 | fora da zona de dor, mas só por depender de `config` |

## 3. Revisão do plano (o que o piloto mostrou)

O piloto funcionou (testes verdes, chamada pelo gateway), mas a métrica derrubou duas premissas do plano original:

1. **"Enxugar o `config` basta" estava errado.** Mesmo sem modelos físicos, `config` continua concreto (A = 0) e cada componente novo que lê configuração aumenta o Ca dele. Ele é volátil (nomes de variáveis de ambiente, URLs, parâmetros de lote), então não pode ser declarado "estável por natureza" honestamente. **Revisão:** `config.py` deixa de existir. A configuração é lida **no ponto de composição** (`main.py`) e entregue por construtor a quem precisa (adaptador do gateway, leitor de tickets, relatório). Nenhum componente importa configuração.
2. **Trocar a chamada não basta para remover a dependência de `llm`.** A feature ainda o importava por um utilitário (`parse_json`). **Revisão:** cada feature interpreta a própria saída (`json.loads`), e `llm.py` é removido assim que a última feature migrar.
3. **Funções com parâmetro extra viram classes com dependência no construtor.** Com a configuração injetada (nome da capacidade, tamanho do lote), passar tudo por parâmetro em cada chamada espalha a montagem pelas rotas. As features viram classes pequenas (`Classifier`, `ReplySuggester`, `OrderExtractor`, `TopicsReporter`) montadas uma vez em `main.py`. É composição, não herança.
4. **Organização:** as features vão para `features/` e os adaptadores concretos para `adapters/`, para que a direção das dependências fique visível na própria árvore: `main → adapters, features`; `features → ports, schemas`; ninguém → `main`.

Estrutura-alvo revisada:

```
helpdesk/
├── main.py                    ponto de composição: lê o ambiente, monta adaptadores e features, define as rotas
├── schemas.py                 tipos de entrada e saída do contrato HTTP
├── ports.py                   TextGenerator, TicketSource (typing.Protocol)
├── adapters/
│   ├── gateway.py             único componente que fala com o AI Gateway
│   └── ticket_file.py         leitura de /data/tickets.jsonl
└── features/
    ├── classification.py
    ├── suggestion.py
    ├── extraction.py
    └── report.py
```

O critério de pronto da seção 1 continua valendo, com um item a mais: **nenhum componente importa configuração; só `main` lê o ambiente**.

## 4. Escala com agente de IA: o handoff

**Agente:** um subagente do Claude Code (modelo Claude), rodando sem supervisão até devolver um relatório. Eu (arquitetura) só aceitei o resultado depois de rodar os juízes por conta própria.

**O que entreguei ao agente** (briefing fechado, sem acesso ao git):

- o objetivo ("refatoração = estrutura muda, comportamento externo não") e a lista do que ele não podia tocar: `tests/`, `gateway/`, `metrics/`, `docs/`, `provider-fake/`, `edge/`, `data/` e o histórico git;
- o piloto já pronto como exemplo (`ports.py`, `adapters/gateway.py`, `classification.py`) e a seção 3 deste plano como estrutura-alvo obrigatória, com nome de cada classe, construtor e capacidade lógica;
- os invariantes que precisavam sobreviver: mensagens e códigos de erro, formato do prompt `TASK: ...`, lotes de 150 processados em sequência com a mesma fusão de temas, rotas síncronas;
- as mudanças de infraestrutura da tag: remover `anthropic` do `requirements.txt` e o `env_file` do serviço `app`;
- **os três juízes, com o comando exato de cada um e a regra "se a suíte falhar, conserte o código, nunca o teste":**
  1. `pytest tests/characterization` → 13 passed, com a suíte intocada;
  2. `python metrics/coupling.py app/helpdesk ...` → nenhum componente na zona de dor fora de `schemas`, e `adapters.gateway` com Ca = 1;
  3. `grep` de nomes físicos e chaves em `app/` vazio, e `docker compose exec app env` sem as chaves.

**O que voltou e como foi julgado:**

| item | o que o agente fez | juiz | veredito |
|---|---|---|---|
| estrutura `features/`, `adapters/`, `ports`, `main` como composição | conforme o briefing | métrica + leitura do código | aceito |
| `config.py`, `llm.py`, `tickets.py` removidos; só `main` lê `os.environ` | conforme o briefing | `grep os.environ app/` → só `main.py` | aceito |
| **desvio:** os adaptadores passaram a importar e herdar a porta (`class GatewayTextGenerator(TextGenerator)`) | Na primeira rodada, seguindo o briefing ao pé da letra ("adaptador não importa nada do helpdesk"), os dois adaptadores mediram Ca = 1, Ce = 0, I = 0, A = 0, D = 1: zona de dor. O agente propôs declarar a porta implementada. | métrica + revisão de design | **aceito**, pelo motivo de design e não pelo número: na inversão de dependência a seta correta é adaptador → porta. Um adaptador que não conhece a porta é um componente concreto do qual outros dependem sem contrato verificável. Com a herança explícita, o verificador de tipos confere a conformidade e a dependência fica visível na árvore. O briefing é que estava errado, e o ADR [0009](adr/0009-portas-e-adaptadores.md) registra a regra corrigida. |
| `max_tokens=2000` agora vai também nas capacidades que eram OpenAI | herdado do piloto | suíte (as saídas fixadas não mudaram) + `/admin/calls` (mesmos tokens de saída) | aceito: nenhuma saída chega perto de 2000 tokens |

Os três juízes, rodados de novo por mim depois do relatório: **13 passed**; métrica abaixo; `grep` vazio; o serviço `app` em `docker compose config` só com `GATEWAY_URL` e `GATEWAY_KEY`, sem `env_file`; `/admin/calls` com `gpt-fake-large` para classify/extract e `claude-fake-large` para suggest/topics, os mesmos da v1.

## 5. Resultado na `v2-decoupled`

[`metrics/results/v2-decoupled.csv`](../metrics/results/v2-decoupled.csv)

| componente | Ca | Ce | I | A | D | zona de dor? |
|---|---|---|---|---|---|---|
| adapters.gateway | 1 | 1 | 0.50 | 0.00 | 0.50 | não |
| adapters.ticket_file | 1 | 1 | 0.50 | 0.00 | 0.50 | não |
| features.classification | 1 | 2 | 0.67 | 0.00 | 0.33 | não |
| features.extraction | 1 | 2 | 0.67 | 0.00 | 0.33 | não |
| features.report | 1 | 2 | 0.67 | 0.00 | 0.33 | não |
| features.suggestion | 1 | 2 | 0.67 | 0.00 | 0.33 | não |
| main | 0 | 7 | 1.00 | 0.00 | 0.00 | não |
| ports | 6 | 0 | 0.00 | 1.00 | 0.00 | não (sobre a Main Sequence) |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 | sim, **exceção declarada** em [0008](adr/0008-leitura-da-metrica.md) |

Critério de pronto: os itens 1 a 5 e o item da revisão foram atendidos. O que todo mundo importa agora é `ports` (abstrato, A = 1) e não mais `config`/`llm` (concretos). A dependência mais pesada do sistema passou a apontar para uma abstração estável.

## 6. Depois da tag: medição da `main`

Na `main` entraram governança e resiliência (só configuração do gateway) e os modos de execução (F2 em SSE, F3 assíncrona). A estrutura definida no plano revisado absorveu as duas mudanças sem perder a forma:

- a execução assíncrona entrou como **mais uma porta** (`JobRunner`/`JobProgress` em `ports.py`) com um adaptador concreto (`adapters.memory_jobs`), montado em `main`. A feature `report` não sabe que roda em background;
- o streaming entrou como mais um método da porta existente (`TextGenerator.stream`), e as exceções do contrato (`GenerationUnavailable`, `GenerationInterrupted`) ficaram na porta. Por isso `ports` vai de A = 1,00 para 0,67 (D = 0,33), ainda longe da zona de dor.

[`metrics/results/main.csv`](../metrics/results/main.csv): nenhum componente na zona de dor além de `schemas` (exceção declarada); `adapters.gateway` com Ca = 1 (só `main`); `features.*` com I = 0,67 e dependentes só de `ports` e `schemas`.
