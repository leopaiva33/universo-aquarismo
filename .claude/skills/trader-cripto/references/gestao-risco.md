# Gestão de Risco

## Dimensionamento de posição (risco fixo)
```
risco_em_moeda   = patrimonio × risco_por_trade        # ex.: 10.000 × 1% = 100 USDT
distancia_stop   = preco_entrada − preco_stop          # ex.: 2 × ATR
quantidade       = risco_em_moeda / distancia_stop
valor_posicao    = quantidade × preco_entrada
valor_posicao    = min(valor_posicao, patrimonio × exposicao_max_por_ativo)
```
Arredonde para baixo segundo `stepSize`/`minNotional` da exchange (via `exchange.markets`).

## Limites recomendados (ponto de partida conservador)
| Regra | Valor padrão |
|---|---|
| Risco por trade | 0,5% – 1% do patrimônio |
| Perda diária máxima | 3% → pausa até o próximo dia |
| Perda semanal máxima | 6% → pausa e revisão |
| Drawdown máximo do sistema | 15% – 20% → desliga e exige revisão humana |
| Exposição por ativo | ≤ 25% do patrimônio |
| Exposição total (spot) | ≤ 100%; em futuros, alavancagem efetiva ≤ 2–3× |
| Posições simultâneas correlacionadas | trate altcoins + BTC como um bloco só |

## Kelly
Kelly completo é agressivo demais e sensível a erro de estimativa. Se usar, aplique
**¼ a ½ Kelly** e com teto pelo risco fixo acima.
`f* = W − (1 − W) / R` (W = taxa de acerto, R = payoff médio).

## Alavancagem e futuros
- O stop deve ser executado **muito antes** do preço de liquidação (margem isolada).
- Inclua funding no cálculo de custo de posições longas.
- Nunca aumente alavancagem para "recuperar" perdas.

## Martingale e anti-padrões
Dobrar a posição após perda leva à ruína com probabilidade alta em sequências de perdas
comuns em cripto. Se o usuário pedir, explique matematicamente (ex.: 7 perdas seguidas
exigem 128× a aposta inicial) e ofereça alternativas (pirâmide em lucro, DCA com teto).

## Risco operacional
- API key sem permissão de saque, com whitelist de IP.
- Ordens sempre com `clientOrderId` idempotente para evitar duplicação em retry.
- Reconciliar estado local × exchange no startup e periodicamente.
- Stop no lado da exchange (ordem stop/OCO) sempre que possível — não depender só do bot vivo.
- Kill switch: cancela ordens abertas, opcionalmente zera posições, envia alerta.
- Riscos de contraparte: não concentrar tudo em uma exchange; preferir autocustódia
  para o capital que não está operando.
