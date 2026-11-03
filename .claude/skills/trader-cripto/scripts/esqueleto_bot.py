"""
Esqueleto de bot de trading cripto (educacional).

Fluxo: dados -> estratégia -> risco -> execução, com a MESMA estratégia
rodando em backtest e em paper/live.

Uso:
    pip install ccxt pandas
    python esqueleto_bot.py backtest --par BTC/USDT --timeframe 4h
    MODO=paper API_KEY=... API_SECRET=... python esqueleto_bot.py live

AVISO: não é recomendação de investimento. Teste em paper trading antes
de usar capital real. Use API keys SEM permissão de saque.
"""
from __future__ import annotations

import argparse
import os
import time
from dataclasses import dataclass

import ccxt
import pandas as pd


# ---------------------------------------------------------------- config
@dataclass
class Config:
    par: str = "BTC/USDT"
    timeframe: str = "4h"
    risco_por_trade: float = 0.01      # 1% do patrimônio
    perda_diaria_max: float = 0.03     # 3%
    exposicao_max: float = 0.25        # 25% do patrimônio por ativo
    taxa: float = 0.001                # 0,1% por lado
    slippage: float = 0.0005           # 0,05%
    atr_stop: float = 2.0
    atr_trailing: float = 3.0


# ------------------------------------------------------------ indicadores
def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df["close"].shift()
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


# -------------------------------------------------------------- estratégia
class TendenciaEMA:
    """Long quando EMA20 > EMA50 e preço > EMA200. Sai no cruzamento inverso."""

    def preparar(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df["ema20"], df["ema50"], df["ema200"] = ema(df.close, 20), ema(df.close, 50), ema(df.close, 200)
        df["atr"] = atr(df)
        df["sinal"] = 0
        df.loc[(df.ema20 > df.ema50) & (df.close > df.ema200), "sinal"] = 1
        return df


# ------------------------------------------------------------------- risco
def tamanho_posicao(patrimonio: float, preco: float, stop: float, cfg: Config) -> float:
    distancia = preco - stop
    if distancia <= 0:
        return 0.0
    qtd = patrimonio * cfg.risco_por_trade / distancia
    return min(qtd, patrimonio * cfg.exposicao_max / preco)


# ---------------------------------------------------------------- backtest
def backtest(df: pd.DataFrame, cfg: Config, capital: float = 10_000.0) -> dict:
    df = TendenciaEMA().preparar(df).dropna()
    caixa, qtd, stop, entrada = capital, 0.0, 0.0, 0.0
    trades, equity = [], []

    # sinal no candle i é executado na abertura do candle i+1 (sem look-ahead)
    for i in range(len(df) - 1):
        row, prox = df.iloc[i], df.iloc[i + 1]
        if qtd > 0:
            stop = max(stop, row.high - cfg.atr_trailing * row.atr)
            saiu_stop = prox.low <= stop
            if saiu_stop or row.sinal == 0:
                preco = (min(stop, prox.open) if saiu_stop else prox.open) * (1 - cfg.slippage)
                caixa += qtd * preco * (1 - cfg.taxa)
                trades.append(preco / entrada - 1)
                qtd = 0.0
        elif row.sinal == 1:
            preco = prox.open * (1 + cfg.slippage)
            stop = preco - cfg.atr_stop * row.atr
            qtd = tamanho_posicao(caixa, preco, stop, cfg)
            caixa -= qtd * preco * (1 + cfg.taxa)
            entrada = preco
        equity.append(caixa + qtd * prox.close)

    eq = pd.Series(equity)
    dd = (eq / eq.cummax() - 1).min()
    ganhos = [t for t in trades if t > 0]
    perdas = [t for t in trades if t <= 0]
    return {
        "retorno_total_%": round((eq.iloc[-1] / capital - 1) * 100, 2),
        "buy_and_hold_%": round((df.close.iloc[-1] / df.close.iloc[0] - 1) * 100, 2),
        "max_drawdown_%": round(dd * 100, 2),
        "trades": len(trades),
        "taxa_acerto_%": round(len(ganhos) / max(len(trades), 1) * 100, 1),
        "profit_factor": round(sum(ganhos) / abs(sum(perdas)), 2) if perdas else None,
    }


# ------------------------------------------------------------------- dados
def baixar_ohlcv(ex: ccxt.Exchange, par: str, tf: str, limite: int = 1000) -> pd.DataFrame:
    dados = ex.fetch_ohlcv(par, tf, limit=limite)
    df = pd.DataFrame(dados, columns=["ts", "open", "high", "low", "close", "volume"])
    df["ts"] = pd.to_datetime(df.ts, unit="ms", utc=True)
    return df.set_index("ts").iloc[:-1]  # descarta o candle ainda aberto


# -------------------------------------------------------------- loop live
def loop_live(cfg: Config) -> None:
    ex = ccxt.binance({
        "apiKey": os.environ["API_KEY"],
        "secret": os.environ["API_SECRET"],
        "enableRateLimit": True,
    })
    if os.getenv("MODO", "paper") == "paper":
        ex.set_sandbox_mode(True)  # testnet
    estrategia = TendenciaEMA()
    while True:
        try:
            df = estrategia.preparar(baixar_ohlcv(ex, cfg.par, cfg.timeframe))
            ultimo = df.iloc[-1]
            print(f"{df.index[-1]} close={ultimo.close:.2f} sinal={ultimo.sinal}")
            # TODO: consultar posição real, checar limites de risco (perda diária),
            # enviar ordem com clientOrderId idempotente + stop na exchange, notificar.
        except ccxt.NetworkError as e:
            print("erro de rede, tentando novamente:", e)
        time.sleep(60)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("modo", choices=["backtest", "live"])
    ap.add_argument("--par", default="BTC/USDT")
    ap.add_argument("--timeframe", default="4h")
    a = ap.parse_args()
    cfg = Config(par=a.par, timeframe=a.timeframe)
    if a.modo == "backtest":
        df = baixar_ohlcv(ccxt.binance({"enableRateLimit": True}), cfg.par, cfg.timeframe)
        print(backtest(df, cfg))
    else:
        loop_live(cfg)
