# Manual — regras administráveis

## O que as regras fazem

Uma regra sugere macro/microcategoria para uma despesa cuja descrição corresponde exatamente após ignorar caixa e espaços repetidos. Acentos e pontuação continuam significativos. Regras não determinam a natureza e nunca são aplicadas sem confirmação humana.

## Criar uma regra

1. Abra **Meus dados locais → Revisar movimentações → Regras de classificação**.
2. Informe a descrição, escolha macro e micro já cadastradas e defina prioridade entre **-1000 e 1000**. Prioridade maior prevalece; regras novas começam em 10.
3. Confirme. A regra fica salva localmente e pode ser usada como sugestão em prévias e revisões futuras. Não reclassifica lançamentos já salvos.

## Prioridade, conflitos e histórico

- Apenas regras ativas da maior prioridade para a descrição correspondente participam da sugestão.
- Um empate na maior prioridade com categorias diferentes fica listado como conflito e não sugere categoria; ajuste prioridade ou categoria. Empates que apontam para a mesma categoria são compatíveis.
- Selecione uma regra salva para editar descrição, categoria, prioridade ou ativação. Desativá-la a remove de futuras sugestões sem apagá-la.
- Cada criação, edição e desativação aparece em **Histórico da regra**. Edições concorrentes são recusadas se a regra mudou desde que o formulário foi carregado; recarregue e revise.
- A regra de origem é registrada no histórico da transação somente se você clicar **Usar sugestão**, mantiver a categoria sugerida e confirmar. Uma escolha manual diferente não é atribuída à regra.

## Origem das regras

- Regras salvas no catálogo SQLite são editáveis e priorizadas.
- Regras inferidas de despesas já confirmadas e da planilha histórica continuam fontes da sessão; regras da planilha não são gravadas automaticamente. Se uma dessas sugestões for útil a longo prazo, crie uma regra salva explicitamente.
- A planilha só é lida após confirmar o mapeamento de colunas. Testes usam somente workbook sintético.

## Backup, migração e testes

A API cria tabelas de regras e histórico de forma aditiva ao abrir o banco. Antes de atualizar dados locais, pare API e UI, faça backup privado de `data/db/` e `data/raw/` e confira a cópia conforme `sprint-06-operation.md`. A migração e a reabertura são testadas com banco sintético.

```powershell
.venv\Scripts\python.exe -m pytest tests/test_finance_domain.py tests/test_persistence.py tests/test_api.py
.venv\Scripts\ruff.exe format --check .
.venv\Scripts\ruff.exe check .
```
