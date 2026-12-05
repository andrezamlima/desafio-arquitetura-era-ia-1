# 0003. A aplicação pede capacidades lógicas; o gateway decide o modelo físico

- Status: aceita
- Data: 2026-12-05
- Nível: solução

## Contexto

Na `v1-coupled`, `config.py` amarra cada feature a um modelo físico (`CLASSIFICATION_MODEL = "gpt-fake-large"` etc.) e cada feature escolhe a função do provider (`call_openai` ou `call_anthropic`). Trocar um modelo exigiu editar código e reconstruir a imagem (dor 4 do diagnóstico). O requisito pede que a aplicação só conheça nomes lógicos e que a troca do modelo físico seja configuração do gateway, com restart só do gateway.

Fatos que pesam no mapeamento (README do provider e Fase 0 do diagnóstico):

- `gpt-fake-large` e `claude-fake-large` são equivalentes: a mesma entrada dá a mesma saída. Conferido em 30 tickets para `classify` e `extract`, além do relatório de um dia;
- os `large` têm 800 ms até o primeiro token e 40 tokens/s; os `mini`, 300 ms e 150 tokens/s, e são de 5 a 17 vezes mais baratos;
- os `mini` têm qualidade inferior em pelo menos uma tarefa ([0005](0005-politica-de-fallback.md) traz a medição).

## Opções consideradas

1. Um nome lógico por tamanho de modelo (`llm-large`, `llm-small`), com a feature escolhendo o tamanho.
2. Um nome lógico por provider (`openai-default`, `anthropic-default`).
3. **Um nome lógico por capacidade de negócio**, um para cada feature.

## Decisão

Opção 3. A feature declara **o que** precisa, e a política de **como** atender (modelo, provider, fallback, timeout) é decidida por capacidade, no gateway. As opções 1 e 2 deixariam na aplicação uma escolha que é de infraestrutura ou de produto (tamanho, provider).

| capacidade lógica (app) | feature | primário | fallback técnico | fallback com modelo fraco |
|---|---|---|---|---|
| `helpdesk-classify` | F1 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | `openai/gpt-fake-mini` |
| `helpdesk-reply` | F2 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `openai/gpt-fake-mini` |
| `helpdesk-topics` | F3 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `openai/gpt-fake-mini` |
| `helpdesk-extract` | F4 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | **nenhum** (falha explícita) |

- Os primários repetem os da v1, para que a refatoração não mude comportamento (a suíte de caracterização fixa saídas dos `large`).
- No gateway, cada destino é um `model_name` próprio: `<capacidade>` (primário), `<capacidade>-backup` (técnico) e `<capacidade>-economy` (modelo fraco). Eles são encadeados em `router_settings.fallbacks`. A chave da aplicação só tem acesso aos 4 nomes públicos ([0006](0006-governanca-chaves-orcamentos-limites.md)).
- O fallback fraco usa o `gpt-fake-mini`, o mais barato dos dois `mini` (US$ 0,15 / 0,60 por 1M tokens).
- Os nomes lógicos são constantes de cada feature em `app/helpdesk/features/*.py`. São o contrato estável entre a aplicação e a infraestrutura e não mudam quando o modelo muda.

## Consequências

- Trocar o modelo de uma capacidade é uma linha em `gateway/config.yaml` e `docker compose restart gateway` (roteiro "Troca de modelo" no README).
- Duas features podem compartilhar um modelo físico sem compartilhar a política: F1 e F4 usam o mesmo `gpt-fake-large`, mas só F4 recusa o modelo fraco.
- Os preços dos 4 modelos físicos são declarados no gateway (`input_cost_per_token`/`output_cost_per_token`). Sem isso o LiteLLM calcula custo zero e o orçamento nunca estoura.

## Evidência

- `grep -rE "gpt-fake|claude-fake" app/` não retorna nada.
- Depois da troca descrita no README, `/admin/calls` mostra o novo modelo na chamada seguinte, e `docker inspect` mostra que o container `app` não foi reiniciado (mesmo `StartedAt`).
