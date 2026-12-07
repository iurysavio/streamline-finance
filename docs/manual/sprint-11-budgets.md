# Manual — orçamentos mensais

## Definição do orçamento

Em **Orçamentos**, escolha o mês e crie um limite positivo em BRL. Informe o valor em reais sem separador de milhares, por exemplo `1250,00`; o app converte diretamente para centavos inteiros. Não há carry-over: cada orçamento se aplica somente ao mês selecionado.

São aceitos quatro escopos independentes: casa inteira, pessoa, macro/microcategoria, ou pessoa+macro/microcategoria. Escopos podem se sobrepor; cada um é acompanhado separadamente e **não se somam** num único teto implícito. O mesmo escopo só pode ter um orçamento ativo no mesmo mês. É possível ajustar o limite ou desativar um orçamento com confirmação; a alteração não modifica transações.

## Realizado

A tela mostra os dois realizados lado a lado:

- **Por compra:** compras à vista na data original e parcelas na competência da fatura.
- **Por caixa:** movimentos de despesa bancária pela data de débito e pagamento de fatura vinculado na data em que saiu da conta. Se o pagamento integral puder ser distribuído com segurança, o detalhamento usa as categorias confirmadas da fatura.

Em ambos, só despesas confirmadas contam. Receitas e transferências não são gastos; estornos/créditos confirmados como despesa reduzem o líquido da categoria e mês. Movimentos pendentes ficam fora do realizado e são contados separadamente como pendências não alocadas. Pagamento parcial ou fatura pendente fica em “Pagamento não distribuído”: entra no orçamento geral, mas não é atribuído a orçamentos de categoria sem base confirmada. Excesso aparece como saldo negativo; os valores não são arredondados.

## Limites

- A Sprint 11 não cria metas semanais, carry-over, projeções ou rateio de pagamentos parciais.
- Os escopos são avaliados independentemente: o mesmo gasto pode aparecer no realizado de um orçamento da casa e de um orçamento de categoria, sem representar gasto duplicado no relatório financeiro.
- Orçamentos são locais no SQLite. Faça backup privado de `data/db/` e `data/raw/` antes da primeira abertura desta versão, conforme `sprint-06-operation.md`.
- Demo não salva orçamentos; use dados locais para criar limites persistentes. Os testes automatizados usam somente banco e movimentos sintéticos.
