# 0004. Modo de execução decidido por feature: síncrono, streaming ou assíncrono

- Status: aceita
- Data: 2026-12-05
- Nível: solução

## Contexto

Na `v1-coupled` as quatro features respondem de forma síncrona, com o resultado inteiro no corpo. A borda (`edge/nginx.conf`) encerra com `504` qualquer requisição que passe 30 s sem receber bytes (`proxy_read_timeout 30s`), e esse limite não pode ser alterado. Medições da v1 pela borda:

| feature | tempo medido na v1 | resultado |
|---|---|---|
| F1 classificar | 1,4 s | 200 |
| F2 sugerir resposta | 16,2 s até o **primeiro** byte (resposta inteira de uma vez) | 200, tela parada 16 s |
| F3 relatório do mês | 30,3 s | `504`; a aplicação segue chamando o provider por mais cerca de 5 min (34 lotes de ~10 s) |
| F4 extrair | 1,3 s | 200 |

A pergunta não é "qual modo adotar", é "qual modo para cada caso de uso". A árvore de decisão usada tem três perguntas: **alguém está esperando agora?**, **cabe no orçamento de latência?** e **é consumível aos poucos?**

## Opções consideradas

Para cada feature: síncrono com timeout explícito; streaming (SSE); Asynchronous Request-Reply (`202` + status + `303`). Para o assíncrono: tarefa no próprio processo ou fila + worker como serviços separados.

## Decisão

### F1 Classificar ticket: síncrono, com timeout explícito

- *Alguém está esperando agora?* Sim: o cliente espera a confirmação na tela, na abertura do ticket.
- *Cabe no orçamento de latência?* Sim: a saída é curta e de valores fixos. 1,4 s no `large` contra a meta de 3 s.
- *É consumível aos poucos?* Não: `{"category", "priority"}` só tem valor completo.

Síncrono. O timeout da feature é **12 s** (`features/classification.py: TIMEOUT_S`): cobre a pior cadeia do gateway (primário travado 4 s → backup) e ainda responde antes de 15 s. Sem modelo disponível, responde `503` explícito.

### F2 Sugerir resposta: streaming (SSE)

- *Alguém está esperando agora?* Sim: o atendente está olhando a tela.
- *Cabe no orçamento de latência?* **Não** se esperar o texto inteiro: são 16 s, e a meta é ver o primeiro trecho em 1,5 s.
- *É consumível aos poucos?* **Sim**: o atendente começa a ler e editar assim que o texto aparece. A saída é longa, e o primeiro token do `large` sai em 0,8 s.

Streaming SSE (`text/event-stream`, eventos `data: {"chunk"}`, `event: end` e `event: error`). O assíncrono não serve aqui: ele libera a conexão, mas não muda o tempo até o primeiro texto, e obrigaria a tela a ficar consultando um status. Detalhes:

- a aplicação espera o **primeiro trecho** antes de abrir o stream. Se nenhum modelo responder, ainda dá para devolver `503` explícito em vez de um `200` vazio;
- depois do primeiro trecho, uma falha vira `event: error` com `{"ticket_id", "message": "A geração foi interrompida"}`, e o stream termina;
- o header `X-Accel-Buffering: no` impede que o nginx da borda acumule os trechos. Sem ele, a borda pode segurar a resposta inteira;
- timeout de leitura de **12 s** sem bytes (`features/suggestion.py`), abaixo dos 30 s da borda.

### F3 Relatório de temas: Asynchronous Request-Reply

- *Alguém está esperando agora?* **Não**: quem pede é um painel interno, e ninguém fica olhando para ele.
- *Cabe no orçamento de latência?* **Não**: 34 lotes de ~10 s; nem com paralelismo cabe com folga nos 30 s da borda, e a meta é aceitar o pedido em 1 s.
- *É consumível aos poucos?* Não: o relatório só faz sentido agregado (as contagens dos lotes são somadas).
- O painel roda no navegador e **não expõe callback**, então webhook está descartado. Resta o polling.

Asynchronous Request-Reply: `POST` → `202 Accepted` com `Location: /reports/topics/status/{id}` e `Retry-After: 5`; o status responde `200 {"state": "pending"|"running", "progress": "1800/5000"}` ou `200 {"state": "failed", "reason": ...}` e, quando termina, `303 See Other` → `GET /reports/topics/{id}` com o relatório.

- **Execução no próprio processo** (`adapters/memory_jobs.py`: pool de threads e estado em memória), sem fila nem worker. A especificação deixa sobreviver a reinício e deduplicar pedidos fora do escopo, e um serviço a mais exigiria justificativa que os requisitos não dão. Se for preciso escalar ou persistir, troca-se o adaptador `JobRunner` (a porta já existe) por fila + worker.
- **Lotes em paralelo** (17 por vez, `REPORT_CONCURRENCY`), fundidos na ordem original, então o resultado é idêntico ao sequencial da v1. O mês fica pronto em cerca de 20 a 30 s em vez de cerca de 5 min 20 s.
- **Prazo da tarefa: 55 s** (`REPORT_DEADLINE_S`). Passado o prazo, a tarefa vira `failed` com motivo e para de disparar lotes. Nenhuma tarefa fica presa em `running`, e a falha fica visível antes de 60 s. Se um lote fica sem modelo (o gateway esgotou a cadeia), a tarefa falha na hora, com o lote e o motivo, e cancela os lotes que ainda não começaram, para não pagar por um relatório que não vai sair.

### F4 Extrair dados do pedido: síncrono, com timeout explícito

- *Alguém está esperando agora?* Sim: a automação de troca e devolução precisa do dado para seguir.
- *Cabe no orçamento de latência?* Sim: 1,3 s, saída curta.
- *É consumível aos poucos?* Não: um campo pela metade é inútil, e um campo errado é prejuízo.

Síncrono, timeout de **12 s**, `503` explícito quando não há modelo confiável. Esse é o caso esperado quando os dois `large` caem, porque F4 não aceita o `mini` ([0005](0005-politica-de-fallback.md)).

## Consequências

- Nenhuma feature depende mais da paciência da borda: F1/F4 terminam em ≤ 15 s, F2 envia bytes desde o primeiro segundo, F3 libera a conexão em menos de 1 s.
- **O contrato mudou para F2 e F3**, deliberadamente e depois da tag `v2-decoupled`. A suíte de caracterização da `main` foi atualizada para o contrato novo (mesmo conteúdo fixado); a das tags continua registrando o contrato antigo.
- O assíncrono cobra estado: relatórios em andamento se perdem se a aplicação reiniciar (fora do escopo, aceito), e a memória cresce com relatórios antigos (sem expiração por ora).
- Cancelar a geração quando o cliente fecha o SSE está fora do escopo: o gateway termina de gerar o texto daquela sugestão.

## Evidência

- `pytest tests/acceptance/test_experience.py`: F1 ≤ 3 s; F2 com primeiro trecho ≤ 1,5 s e antes da metade do total (medido: 1,08 s de 16,5 s); F3 aceito em ≤ 1 s (medido: 0,25 s), relatório com `total_tickets = 5000` e 34 chamadas `topics` em `/admin/calls`.
- `pytest tests/acceptance/test_resilience.py`: `midstream_error` vira `event: error`; os dois providers em `error_500` levam a F3 a `failed` com motivo em ≤ 60 s; F1 com o primário em `timeout` responde em ≤ 15 s (medido: 5,4 s, via backup).
