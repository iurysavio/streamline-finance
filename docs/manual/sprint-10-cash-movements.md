# Manual — receitas e transferências

## Consultar movimentos

Em **Análise de gastos**, despesas permanecem no gráfico, cards e tabela. A área **Receitas e transferências bancárias** mostra:

- receita líquida: soma assinada dos movimentos confirmados como Entrada;
- transferências recebidas: soma dos valores positivos confirmados como Transferência;
- transferências enviadas: soma dos valores absolutos negativos confirmados como Transferência.

Os números respeitam intervalo e pessoa selecionados. Entradas e transferências não entram no total de despesas. Valores continuam em centavos inteiros e BRL.

## Revisar natureza

Movimentos importados começam pendentes. Em **Revisar movimentações**, confira data, origem, descrição e valor; selecione Despesa, Entrada ou Transferência e confirme. Não classifique um pagamento de fatura como despesa se as compras do cartão também estiverem importadas: corrija-o como Transferência e vincule-o à fatura em **Conciliar faturas**.

Classificação incorreta de movimento já revisado pode ser corrigida em **Já revisadas**. O valor permanece intacto e o histórico registra estado anterior e novo. Ao transformar uma Transferência em Despesa quando a descrição indica pagamento de fatura, o app avisa do risco de dupla contagem.

## Interpretação e limites

- A natureza é uma decisão humana; sinal ou descrição não mudam automaticamente o tipo.
- Receitas negativas são somadas com o sinal preservado e podem reduzir a receita líquida exibida; confira natureza e sinal no extrato.
- Transferências recebidas e enviadas são mostradas separadas, sem compensação e sem serem tratadas como renda ou gasto.
- No caixa, pagamento integral vinculado e fatura revisada é detalhado pelas categorias das despesas subjacentes. Pagamento parcial ou fatura com pendências permanece como **Pagamento não distribuído**; a aplicação não inventa rateio.
- Demo usa somente salários e transferências fictícios em memória. Confirme movimentos reais apenas em **Meus dados locais**, após revisar a linha original.

Consulte backup e recuperação em `docs/manual/sprint-06-operation.md` antes de usar versão que altera o esquema local.
