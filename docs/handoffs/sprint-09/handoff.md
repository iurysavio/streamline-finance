# Handoff — Sprint 9: regras administráveis

## Estado

Sprint 8 e Sprint 9 aceitas explicitamente pelo usuário. **Regras administráveis concluídas** e checkpoint na branch `feat/category-rules-management`.

## Objetivo e decisões

- Regras persistentes por descrição exata, macro/micro, prioridade de -1000 a 1000, estado ativo e histórico de criação/edição/desativação.
- Maior prioridade vence; empate na prioridade máxima com categorias diferentes não sugere classificação e exige resolução manual.
- Regras são sugestões. Apenas aceitar uma sugestão sem alterá-la registra a regra de origem na revisão da transação; escolhas manuais não recebem proveniência inventada.
- Regras criadas a partir do workbook continuam efêmeras até cadastro explícito; alteração de regra não reclassifica transações antigas.
- Migração do SQLite é aditiva e deve ser ensaiada com banco sintético; backup privado precede execução local com dados.
- UI inclui criação, edição, prioridade, ativação/desativação, conflitos na prioridade máxima e histórico. API limita prioridade e usa timestamp de versão para recusar atualizações concorrentes.

## Verificações e próximo passo

- `.venv/Scripts/python.exe -m pytest`: **158 testes passaram** no Windows/Python 3.12, incluindo prioridade/conflito, CRUD/histórico, gestão via Streamlit e proveniência em transação confirmada.
- `.venv/Scripts/ruff.exe format --check .` e `.venv/Scripts/ruff.exe check .`: passaram; 64 arquivos verificados.
- `py -3.15 -m uv lock --check --offline` e `rtk git diff --check`: passaram.
- Antes de iniciar a API com as tabelas novas, os processos foram parados; `data/db/` e `data/raw/` foram copiados para `data/backups/`. Hashes conferiram com os arquivos originais e `PRAGMA integrity_check`/`foreign_key_check` passaram na cópia. API e UI reiniciaram em loopback e `/categorization-rules` respondeu.
- Nenhuma linha financeira real foi aberta pelos testes, impressa ou alterada pelo fluxo de regra. A migração adicionou o catálogo e o histórico sem editar transações/categorias existentes.

Próxima sprint autorizada pelo usuário: **Sprint 10 — Receitas e transferências** (plano v1, item 2). Iniciá-la em branch separada a partir do checkpoint desta sprint.
