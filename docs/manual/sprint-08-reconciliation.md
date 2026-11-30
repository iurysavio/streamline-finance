# Manual — conciliar pagamentos e ler duas visões de gastos

## Finalidade e pré-verificações

Este roteiro é local, em BRL, e mantém CSVs, banco e datas originais. Antes de executar a API com esta versão, pare os processos e faça uma cópia privada conjunta de `data/db/` e `data/raw/` conforme `sprint-06-operation.md`. A abertura da API cria duas tabelas novas, sem alterar transações existentes; a migração e restauração são testadas somente com dados sintéticos. Não use arquivos pessoais em testes, logs ou documentação.

## Revisar faturas e definir tipo de compra

1. Importe cada fatura em **Meus dados locais → Importar extrato**, escolhendo cartão, pessoa e competência. As linhas entram pendentes; confirme cada despesa e sua categoria em **Revisar movimentações → Pendentes**. Créditos e pagamentos na própria fatura exigem revisão de natureza; não classifique um pagamento como compra.
2. Em **Já revisadas → Definir compra à vista ou parcela**, selecione uma despesa do cartão e confirme seu tipo. O C6 pode sugerir **À vista** somente quando seu campo Parcela está inequivocamente marcado como `Única`; Nubank e parcelas alteradas por editor exigem escolha manual. A sugestão nunca grava automaticamente. Se o tipo ainda não foi confirmado, a compra continua por competência na visão por compra e aparece um alerta.
3. A data original de compra continua no banco. Compras confirmadas à vista usam essa data na visão **Gastos por compra**; parcelas usam o mês da fatura. Nenhum dia fictício é atribuído às parcelas no gráfico diário/semanal: elas são somadas no mês e indicadas em subtotal separado.

## Vincular um pagamento à fatura

1. Confirme o pagamento no extrato bancário como **Transferência**. Se ele já foi confirmado como despesa, corrija-o em **Já revisadas** segundo `sprint-08-corrections.md`. Antes de vincular, confira titular, cartão, valor e datas da fatura e do débito; valores iguais não provam que a relação é correta.
2. Em **Revisar movimentações → Conciliar faturas**, escolha a fatura. Confira o **total calculado do CSV**, o total já pago e a diferença, além da composição por categorias. Escolha uma saída bancária confirmada como Transferência da mesma pessoa, marque a confirmação e clique **Vincular pagamento à fatura**. Nenhuma despesa de cartão, pagamento ou CSV é apagado.
3. Pode vincular mais de um pagamento à mesma fatura. O mesmo pagamento só pode pertencer a uma fatura; cartão, pessoa ou natureza incompatíveis são recusados. **Desvincular pagamento** exige confirmação e registra o histórico; também é preciso desvincular antes de mudar a natureza desse pagamento.
4. Se um pagamento for parcial, houver vários pagamentos ou a fatura não estiver toda revisada, cada débito aparece na visão de caixa como **Fatura / Pagamento não distribuído** na data do pagamento. O detalhamento da fatura permanece disponível separadamente; não há rateio imaginado por categoria. A tela mostra a soma bruta dos movimentos do CSV e, separadamente, o total de despesas confirmadas; movimentos marcados Transferência/Entrada não entram nas categorias de despesa. Enquanto houver pendências, a diferença entre despesas e pagamentos fica indefinida. Se houver uma única quitação integral, nenhuma linha pendente e todas as despesas estiverem categorizadas, o caixa distribui o valor pelas categorias da fatura, incluindo estornos confirmados que reduzem o gasto.

## Usar o painel

- Em **Análise de gastos**, selecione **Gastos por compra** ou **Fluxo de caixa**. Pessoa, intervalo, gráfico, cards, tabela e categorias usam a mesma visão. A visão por compra inclui despesas bancárias confirmadas e compras do cartão confirmadas; o pagamento do cartão, como transferência, fica fora. Em presença de parcelas, o intervalo selecionado é ampliado aos meses completos e a comparação usa meses completos anteriores.
- **Fluxo de caixa** usa a data efetiva do débito bancário. Somente transferências bancárias explicitamente vinculadas a faturas entram como pagamento de cartão; transferências não vinculadas não aparecem como despesa. A quitação integral pode ser destrinchada pelas categorias da fatura. Na tabela, `Data` é a data de saída do caixa e `Compra original` preserva a data da compra quando o pagamento está distribuído.
- O catálogo de categorias e os relatórios armazenam centavos inteiros. Macro/micro são filtros globais do painel; o gráfico pode detalhar por pessoa, macro ou micro. **Sem categoria** e **Pagamento não distribuído** aparecem nos gráficos quando aplicável, preservando reconciliação sem uma tabela adicional na Análise. Filtros locais da tabela de despesas não mudam cards/gráficos. As visões são diferentes e seus totais mensais não precisam ser iguais.
- Em **Gastos por compra**, selecionar um intervalo que cruza uma competência inclui os meses completos. Macros/micros filtram cards, comparação, gráfico e tabela ao mesmo tempo. A tabela mantém também filtros locais por descrição, tipo de pagamento, valor e data.
- Em **Dia a dia** e **Semana a semana**, compras à vista continuam no dia original. Parcelas e lançamentos ainda não classificados à vista/parcela ficam fora dos pontos com data exata e aparecem num subtotal do recorte; **Ver mês a mês** ajusta o gráfico para as competências completas. O eixo de um único ponto usa escala e rótulo de calendário.
- No cadastro de categoria, escolha uma macrocategoria existente quando quiser acrescentar uma microcategoria. Isso evita variações de escrita na mesma macro; use **Nova macrocategoria** somente para criar uma nova.

## Recuperação e verificação

- Se a API estiver indisponível, inicie-a em loopback conforme `sprint-06-operation.md`. Se não achar a fatura ou pagamento, confirme que ambos foram importados e que o pagamento é uma saída bancária marcada Transferência. Se houver divergência, mantenha o vínculo sem distribuição e confira as linhas originais; nunca ajuste valores para forçar correspondência.
- Para desfazer uma ligação incorreta, use **Desvincular pagamento**; para mudar uma classificação incorreta, use **Já revisadas**. Os eventos permanecem no histórico. Reimportar o mesmo CSV não duplica transações nem altera decisões humanas.
- Em desenvolvimento, `.venv/Scripts/python.exe -m pytest tests/test_invoice_reconciliation.py` usa apenas banco temporário e CSV inventado. A validação de dados pessoais deve ocorrer somente na interface local, sem copiar resultados para arquivos rastreados.
