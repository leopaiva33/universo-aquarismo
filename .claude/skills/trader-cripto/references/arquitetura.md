# Arquitetura do Sistema

```
            ┌──────────────┐
            │ config/.env  │
            └──────┬───────┘
┌─────────┐   ┌────▼──────┐   ┌──────────┐   ┌───────────┐   ┌────────────┐
│  Dados  ├──►│ Estratégia├──►│  Risco   ├──►│ Execução  ├──►│ Portfólio  │
│ (OHLCV, │   │ (sinais)  │   │(aprova e │   │(backtest/ │   │ /Estado    │
│ ticker) │   └───────────┘   │dimensiona│   │ paper/live│   │ (SQLite)   │
└─────────┘                   └──────────┘   └───────────┘   └─────┬──────┘
                                                                   │
                                              ┌────────────────────▼──┐
                                              │ Logs + Alertas + Kill │
                                              └───────────────────────┘
```

## Estrutura de pastas sugerida (Python)
```
bot/
  config.py          # carrega .env e YAML de parâmetros
  data.py            # download/caching de OHLCV (ccxt fetch_ohlcv), validação de lacunas
  indicators.py
  strategies/
    base.py          # interface: gerar_sinal(df) -> Sinal
    tendencia_ema.py
  risk.py            # dimensionamento, limites diários, kill switch
  execution/
    base.py          # interface: enviar_ordem, cancelar, posicoes, saldo
    backtest.py      # simula preenchimento no open do próximo candle + taxa + slippage
    paper.py         # usa testnet ou simula com preço ao vivo
    live.py          # ccxt com chaves reais
  portfolio.py       # posições, PnL, persistência em SQLite
  notify.py          # Telegram/e-mail
  main.py            # loop: a cada candle fechado → dados → sinal → risco → execução
backtest.py          # CLI de backtest + relatório de métricas
tests/
.env.example         # EXCHANGE, API_KEY, API_SECRET, MODO=paper
```

## Decisões técnicas
- **ccxt** abstrai dezenas de exchanges (REST); `ccxt.pro` ou WebSocket nativo para
  dados em tempo real quando o timeframe for curto.
- Use `exchange.set_sandbox_mode(True)` quando a exchange tiver testnet.
- Respeite `exchange.rateLimit` (`enableRateLimit=True`) e trate
  `NetworkError` com retry exponencial; `ExchangeError` não deve ser repetido cegamente.
- Opere apenas em **candles fechados** para evitar repaint.
- Horário sempre em UTC internamente.
- Persistência mínima: SQLite com tabelas `ordens`, `trades`, `posicoes`, `equity_diaria`.
- Implantação: VPS ou container com reinício automático (systemd/Docker `restart: always`),
  relógio sincronizado (NTP) e monitoramento de heartbeat.

## Alternativas prontas
Se o usuário preferir não programar do zero, apresente frameworks open source como
**Freqtrade**, **Hummingbot**, **Jesse**, **backtesting.py** ou **vectorbt** — com
prós e contras — e adapte a estratégia ao formato deles.

## Testes
- Testes unitários de indicadores (comparar com valores conhecidos).
- Testes do módulo de risco (tamanho de posição, arredondamento, limites).
- Teste de "nenhum look-ahead": sinal calculado com dados até *t* não muda ao adicionar *t+1*.
