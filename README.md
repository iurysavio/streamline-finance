# streamline-finance

## Planos do projeto

Leia os planos incrementais em [`docs/plans/`](docs/plans/README.md). Nenhuma sprint começa sem o aceite explícito do usuário: primeiro os planos v0–v3, depois cada sprint concluída antes da próxima.

O roteiro e o estado de continuidade da Sprint 0 ficam em [`docs/handoffs/sprint-00/handoff.md`](docs/handoffs/sprint-00/handoff.md).

Para preparar e operar a aplicação local, siga o [manual de operação e recuperação](docs/manual/sprint-06-operation.md). `uv sync --locked` instala o pacote `src/` no ambiente virtual; FastAPI e Streamlit são executados localmente.

O domínio financeiro e as regras de categoria em andamento estão descritos no [manual da Sprint 1](docs/manual/sprint-01-domain.md), com continuidade em [`docs/handoffs/sprint-01/handoff.md`](docs/handoffs/sprint-01/handoff.md).

A prévia em memória do extrato Nubank está explicada no [manual da Sprint 2](docs/manual/sprint-02-import-preview.md), com continuidade em [`docs/handoffs/sprint-02/handoff.md`](docs/handoffs/sprint-02/handoff.md).

Para persistência local, importações idempotentes e revisão de possíveis pagamentos de fatura, consulte o [manual da Sprint 3](docs/manual/sprint-03-storage.md) e [`docs/handoffs/sprint-03/handoff.md`](docs/handoffs/sprint-03/handoff.md).

A API local está descrita no [manual da Sprint 4](docs/manual/sprint-04-api.md), com continuidade em [`docs/handoffs/sprint-04/handoff.md`](docs/handoffs/sprint-04/handoff.md).

A interface Streamlit e o painel de despesas são documentados no [manual da Sprint 5](docs/manual/sprint-05-streamlit.md), com continuidade em [`docs/handoffs/sprint-05/handoff.md`](docs/handoffs/sprint-05/handoff.md).

O roteiro de aceite e recuperação do v0 está no [handoff da Sprint 6](docs/handoffs/sprint-06/handoff.md).

Importação de faturas e as duas visões do painel: [manual da Sprint 7](docs/manual/sprint-07-invoices.md) e [conciliação da Sprint 8](docs/manual/sprint-08-reconciliation.md). Status de desenvolvimento em [docs/handoffs/sprint-08/handoff.md](docs/handoffs/sprint-08/handoff.md).

Regras de categoria editáveis e priorizadas: [manual da Sprint 9](docs/manual/sprint-09-rules.md) e [handoff](docs/handoffs/sprint-09/handoff.md).

Receitas, transferências e caixa: [handoff da Sprint 10](docs/handoffs/sprint-10/handoff.md).

Orçamentos mensais (Sprint 11): [manual](docs/manual/sprint-11-budgets.md) e [handoff](docs/handoffs/sprint-11/handoff.md).

Próxima etapa: revisão em lote e automação segura (Sprint 12), conforme [plano v1](docs/plans/v1.md).

## Configuração do OpenCode

Este repositório inclui configuração e exemplos do OpenCode em `.opencode/`:

```text
.opencode/
├── opencode.json
├── agents/
│   └── finance-reviewer.md
├── commands/
│   └── review-finance.md
└── skills/
    └── financial-data/
        └── SKILL.md
```

- **Agente:** `finance-reviewer` revisa mudanças financeiras sem editar arquivos.
- **Skill:** `financial-data` orienta cuidados com valores, arredondamento, moeda e datas.
- **Comando:** execute `/review-finance` para revisar mudanças; você pode acrescentar um foco específico ao comando.

O OpenCode encontra agentes, comandos e skills nessas pastas automaticamente. Mantenha segredos fora dos arquivos versionados. Depois de alterar arquivos de configuração, reinicie o OpenCode para carregar as mudanças.
