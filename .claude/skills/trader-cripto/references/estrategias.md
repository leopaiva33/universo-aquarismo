# Catálogo de Estratégias

Cada estratégia tem um regime de mercado onde funciona melhor. Combine com um **filtro de
regime** (ex.: ADX, inclinação da média de 200, volatilidade realizada) para evitar operar
a estratégia errada no momento errado.

## 1. Seguimento de tendência (médias móveis + ADX)
- **Ideia:** cripto tem tendências longas e fortes; capturar a parte do meio.
- **Entrada:** EMA rápida (20) cruza acima da lenta (50); filtro ADX(14) > 20 e preço > EMA(200).
- **Saída:** cruzamento inverso ou trailing stop de 3×ATR.
- **Perfil:** taxa de acerto baixa (30–45%), payoff alto. Sofre em mercado lateral.
- **Timeframes:** 4h–1d.

## 2. Breakout de Donchian (Turtle simplificado)
- **Entrada:** fechamento acima da máxima dos últimos N candles (20 ou 55).
- **Saída:** fechamento abaixo da mínima dos últimos N/2 candles; stop 2×ATR.
- **Perfil:** similar à tendência; bom em expansões de volatilidade.

## 3. Reversão à média (Bollinger + RSI)
- **Ideia:** em lateralização, excessos tendem a voltar à média.
- **Entrada long:** fechamento abaixo da banda inferior (20, 2σ) E RSI(14) < 30 E ADX < 20.
- **Saída:** retorno à média (SMA 20) ou stop fixo/ATR; saída por tempo (ex.: 10 candles).
- **Perfil:** acerto alto, payoff baixo. Perigosa em tendência forte de queda — filtro de regime obrigatório.
- **Timeframes:** 15m–4h.

## 4. Grid trading
- **Ideia:** ordens de compra/venda escalonadas em uma faixa de preço.
- **Parâmetros:** limite inferior/superior, nº de níveis, capital por nível.
- **Riscos:** rompimento da faixa para baixo deixa o usuário carregando posição perdedora;
  definir stop abaixo da faixa e capital máximo alocado.
- **Bom para:** pares laterais e de alta liquidez; usar ordens maker para reduzir taxa.

## 5. DCA inteligente (acumulação)
- **Ideia:** compras periódicas, com aporte maior quando o preço está "barato" relativo
  (ex.: abaixo da média de 200 dias, Mayer Multiple < 1, RSI semanal baixo).
- **Perfil:** de longo prazo, baixa complexidade; não é trading de curto prazo.
- Opcional: realização parcial quando muito acima da média (ex.: Mayer > 2,4).

## 6. Momentum cross-sectional (rotação)
- **Ideia:** a cada período (semanal), comprar os K ativos com maior retorno nos últimos
  N dias dentro de um universo líquido (top 20 por volume), filtrado por BTC acima da EMA 200.
- **Riscos:** alta correlação entre altcoins; custo de rebalanceamento; survivorship bias no backtest.

## 7. Arbitragem / market making (avançado)
- Exige baixa latência, gestão de inventário e capital em várias exchanges.
- Margens finas que somem com taxas e transferências. Só recomendar para usuários avançados.

## Indicadores de apoio
| Indicador | Uso |
|---|---|
| EMA/SMA | tendência, suporte dinâmico |
| ADX | força da tendência (filtro de regime) |
| ATR | volatilidade → stops e tamanho de posição |
| RSI | sobrecompra/sobrevenda, divergências |
| Bandas de Bollinger | desvio da média, compressão de volatilidade |
| Volume / OBV / VWAP | confirmação, preço médio intradiário |
| Funding rate / open interest | sentimento em perpétuos |

Biblioteca sugerida: `pandas-ta` ou `ta` (Python); implemente manualmente se quiser zero dependências.
