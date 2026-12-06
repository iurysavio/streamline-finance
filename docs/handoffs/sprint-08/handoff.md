# Handoff — Sprint 8: conciliação de faturas

## Status

Sprint 7 e Sprint 8 aceitas explicitamente pelo usuário. **Conciliação, visões de compra/caixa, revisão de parcelas e correção de transações implementadas e aceitas.** A branch `feat/invoice-spending-cashflow-views` registra o checkpoint.

## Etapa de correção

- API e repositório têm fluxo separado do registro inicial para alterar uma classificação já confirmada. O pedido compara natureza e categoria anteriores; se houver mudança concorrente ou nenhum ajuste, retorna conflito sem sobrescrever. A atualização e os eventos de auditoria ocorrem na mesma transação SQLite. Os valores, datas, arquivos brutos e identificadores continuam intactos.
- Streamlit oferece **Já revisadas** na página de revisão: filtros por mês original, pessoa, origem, natureza e descrição, seleção de um movimento e prévia do impacto em centavos formatados em BRL. Após confirmar, permite consultar o histórico. Há opção de recarregar quando a classificação mudou durante o preenchimento.
- Testes de integração usam somente CSV inventado, FastAPI TestClient, AppTest e banco temporário. Cobrem correção de pagamento bancário de despesa para transferência, recalcular gasto sem mexer nas outras compras, bloqueios de confirmação ausente/estado desatualizado, mudança de categoria, reabertura e reimportação idempotente.
- Operação documentada em `docs/manual/sprint-08-corrections.md`. O banco local do usuário não é usado nos testes nem tem transações modificadas automaticamente.

## Conciliação e visões

- Vínculo explícito e reversível pagamento bancário ↔ fatura, limitado à mesma pessoa e à saída bancária confirmada como Transferência. Um pagamento não pode vincular duas faturas; vários pagamentos podem compor uma fatura. Pagamentos parciais ou faturas incompletamente revisadas são mostrados no caixa como **Pagamento não distribuído**. Uma única quitação integral sem linhas pendentes distribui o valor apenas entre despesas e estornos confirmados e categorizados; linhas confirmadas como Transferência/Entrada da própria fatura são excluídas das categorias e permanecem auditáveis. A soma bruta do CSV e a soma das despesas confirmadas são mostradas separadamente.
- Classificação humana da despesa do cartão como **à vista** ou **parcela**. C6 sugere à vista somente para o campo literal Única de saídas; sugestões não gravam. Outros lançamentos sem decisão continuam agrupados na competência com alerta. Datas/valores originais não são alterados. A comparação de gastos por compra usa meses completos quando existem parcelas.
- O painel alterna Gastos por compra e Fluxo de caixa, exibindo os totais e categorias coerentes com a visão. À vista usa dia original; parcela usa competência mensal; caixa usa data efetiva do débito. Gráficos diários/semanais não atribuem um dia inventado às parcelas: apresentam subtotal à parte. API oferece leitura por visão por parâmetro opcional mantendo o contrato anterior como padrão (`invoice`).
- Cadastro de categoria seleciona macro existente para criar novas micros, reduzindo erros de grafia; pagamentos de fatura corrigidos de Transferência para Despesa exibem aviso de risco de dupla contagem.
- Análise não duplica o detalhamento em uma tabela de categorias; macro/micro são filtros globais aplicados antes dos cards, comparação, gráfico e tabela de movimentos. Filtros locais da tabela permanecem limitados a ela. Parcelas sem granularidade diária ficam em subtotal, com atalho para mês a mês; eixo Plotly de ponto único usa intervalo e rótulo de calendário.
- Demo limita os lançamentos sintéticos do mês corrente a datas não futuras, mantendo a análise interativa também no primeiro dia do mês.
- SQLite adiciona duas tabelas sem modificar transações existentes; registros de vínculo e classificação ficam no histórico. Migração e visualização foram testadas somente com bancos e CSVs sintéticos. O importador C6 original não tenta interpretar campos Parcela alterados por editor.
- Procedimento local e limites em `docs/manual/sprint-08-reconciliation.md`. A classificação manual anterior permanece válida; pagamento só entra no caixa como quitação de cartão depois do vínculo humano.

## Verificações desta etapa

- `.venv/Scripts/python.exe -m pytest`: **153 testes passaram** no Windows/Python 3.12, incluindo filtros globais, subtotal de parcelas, eixo Plotly de ponto único, pagamentos parciais, estornos, interface, reabertura do banco e reimportação.
- `.venv/Scripts/ruff.exe format --check .` e `.venv/Scripts/ruff.exe check .`: passaram; **62 arquivos verificados**.
- `py -3.15 -m uv lock --check --offline` e `rtk git diff --check`: passaram. Dados reais em `data/` continuam ignorados e não foram utilizados como fixtures.
- Antes de iniciar a API com o esquema aditivo, os processos foram parados e `data/db/` e `data/raw/` receberam cópia privada em `data/backups/`; hashes conferiram com as origens, `PRAGMA integrity_check` e `PRAGMA foreign_key_check` passaram no banco copiado. API e Streamlit foram iniciados em loopback e os endpoints `/health`, `/_stcore/health` e esquema da nova rota foram verificados, sem importar ou imprimir movimentações reais.
- A branch está disponível para validação em `http://127.0.0.1:8501`. As tabelas novas só armazenam tipo de compra e vínculo pagamento/fatura; nenhum lançamento real foi reclassificado ou vinculado durante a migração. API e UI estão ativas e respondem em loopback.

## Próximo passo

Sprint 9 — Regras administráveis, plano v1 item 1, está implementada em `feat/category-rules-management`; consulte seu handoff para validação e aceite.
