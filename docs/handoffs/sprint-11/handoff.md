# Handoff — Sprint 11: orçamentos mensais

## Estado

Sprints 9 e 10 aceitas. **Sprint 11 aceita pelo usuário** e concluída tecnicamente na branch `feat/monthly-budgets`.

## Políticas confirmadas

- Realizado é apresentado nas duas bases: gastos por compra e fluxo de caixa.
- Escopos independentes: casa inteira, pessoa, macro/microcategoria, pessoa+macro/microcategoria.
- Orçamentos são mensais, sem carry-over; um único orçamento ativo por escopo/mês. Escopos sobrepostos não são somados.
- Apenas despesas confirmadas compõem o realizado. Estornos reduzem o líquido no mês/categoria correspondente. Pendências não entram no gasto realizado e são exibidas separadamente.
- Pagamentos de fatura não distribuídos entram no escopo geral de caixa e permanecem separados de orçamentos de categoria; não há rateio presumido.
- Dinheiro permanece em centavos inteiros; entrada da UI é texto decimal validado, sem cálculo monetário em `float`.

## Verificações e próximo passo

- `.venv/Scripts/python.exe -m pytest`: **173 testes passaram** no Windows/Python 3.12, incluindo escopos, centavos, períodos, estornos, transferências, pagamentos vinculados e tela Streamlit.
- `.venv/Scripts/ruff.exe format --check .` e `.venv/Scripts/ruff.exe check .`: passaram; 70 arquivos verificados.
- `py -3.15 -m uv lock --check --offline`, `rtk git diff --check` e `git check-ignore` para banco, CSV e backup: passaram.
- O esquema de orçamento é aditivo; testes de migração usam SQLite temporário. Antes de iniciar a API local com a tabela `budgets`, fazer cópia privada e verificar `data/db/` + `data/raw/`.

O usuário aceitou a Sprint 11 com “prossiga”. Backup local foi criado e verificado antes de iniciar a API; o esquema aditivo foi aplicado sem alterar transações. API e Streamlit responderam em `127.0.0.1:8000` e `127.0.0.1:8501`.

Próximo passo: Sprint 12 — revisão em lote e automação segura, em branch separada.
