# 0001. Aceitar só providers homologados, acessados por um gateway, com teto mensal de gasto

- Status: aceita
- Data: 2026-12-05
- Nível: corporativa

## Contexto

Três meses depois da primeira versão do helpdesk com IA:

- cada feature escolheu seu provider "porque funcionou melhor no teste" (F1 e F4 na OpenAI, F2 e F3 na Anthropic). Ninguém decidiu, no nível da empresa, quais providers são aceitos;
- as chaves dos providers ficam na configuração da aplicação (`app/helpdesk/config.py` lê `FAKE_OPENAI_KEY` e `FAKE_ANTHROPIC_KEY`), então qualquer serviço com acesso ao ambiente pode gastar em nome da empresa;
- não há limite de gasto. O diagnóstico mostrou que um único pedido do relatório do mês, abandonado pela borda com `504` em 30 s, continua consumindo por mais cerca de 5 minutos: 34 chamadas, 222 mil tokens de entrada, cerca de US$ 0,85 que ninguém recebe (ver "Diagnóstico da v1" no README). Repetido algumas vezes por dia, vira custo sem dono.

Essas são decisões de qual problema a empresa aceita ter: com quem ela tem contrato, quem pode gastar e quanto. Não são decisões de uma feature.

## Opções consideradas

1. Cada time escolhe seus providers e controla o próprio gasto (estado atual).
2. Lista de providers homologados, mas cada aplicação continua com as próprias chaves.
3. Lista de providers homologados, acesso **somente** por um gateway corporativo que guarda as credenciais, e teto mensal de gasto por aplicação aplicado pelo gateway.

## Decisão

Opção 3.

- **Providers homologados:** OpenAI e Anthropic, os dois com contrato vigente. Os modelos `large` dos dois são equivalentes, o que permite que um seja a contingência do outro. Um provider novo só entra por decisão de arquitetura corporativa e por configuração do gateway.
- **Credenciais:** as chaves dos providers ficam só no gateway. Aplicações recebem uma chave do gateway, revogável e com limites próprios.
- **Teto de gasto:** cada aplicação tem um orçamento mensal no gateway. Para o helpdesk são **US$ 50,00 a cada 30 dias**. Ao atingir o teto, o gateway recusa novas chamadas, o que é preferível a uma conta-surpresa: a área responsável decide se aumenta o teto.

## Consequências

- Trocar ou acrescentar provider deixa de ser projeto de cada time: é configuração do gateway ([0003](0003-capacidades-logicas-e-mapeamento.md)).
- O gateway vira peça crítica da operação ([0002](0002-ai-gateway-litellm.md)).
- O teto pode interromper o helpdesk no fim do mês se o uso crescer. O gasto precisa ser acompanhado (`/key/info` no gateway), e o teto revisado quando a demanda mudar.

## Evidência

- `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` não retorna nada; `docker compose exec app env` não contém as chaves.
- `gateway/bootstrap_keys.py` cria a chave do helpdesk com `max_budget: 50.0` e `budget_duration: "30d"`. A mesma regra com valor pequeno é demonstrada no roteiro de governança do README ([0006](0006-governanca-chaves-orcamentos-limites.md)).
