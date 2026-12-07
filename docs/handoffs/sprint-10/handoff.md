# Handoff — Sprint 10: receitas e transferências

## Estado

Sprints 9 e 10 aceitas explicitamente pelo usuário. **Sprint 10 concluída**; Sprint 11 — Orçamentos autorizada e em implementação na branch `feat/monthly-budgets`.

## Objetivo e decisões

- Despesas continuam sendo a única natureza incluída nos relatórios de gastos. Receitas líquidas e transferências recebidas/enviadas são mostradas separadamente por valor assinado, preservando centavos inteiros.
- A visão de caixa separa movimentos bancários das compras do cartão. Pagamentos vinculados à fatura substituem o débito por detalhes de despesas categorizadas apenas em caso de quitação integral, única e revisada; saldo parcial ou pendências aparecem como pagamento não distribuído.
- Movimentos da própria fatura classificados como Transferência/Entrada não viram despesas e não distorcem o total de compras/pagamentos. Créditos confirmados como despesa reduzem os gastos por categoria.
- Demo contém exemplos somente sintéticos de salário e transferências de entrada/saída, revisáveis sem persistir.
- A aplicação oferece aviso quando descrição de pagamento de fatura permanece classificada como despesa na visão de compra.

## Verificações e próximo passo

- `.venv/Scripts/python.exe -m pytest`: **162 testes passaram** no Windows/Python 3.12, incluindo valores positivos/negativos, exclusão de transferências das despesas, visão de caixa, reconciliação e Demo.
- `.venv/Scripts/ruff.exe format --check .`, `.venv/Scripts/ruff.exe check .`, `py -3.15 -m uv lock --check --offline` e `rtk git diff --check`: passaram.
- Banco, CSVs e backups de `data/` permanecem ignorados pelo Git. Sprint 10 não adiciona migração de esquema.

Próxima sprint autorizada: **Sprint 11 — Orçamentos**, em branch própria. A definição de qual visão alimenta o realizado do orçamento precisa ser confirmada antes da implementação dos cálculos.
