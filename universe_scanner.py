import pandas as pd
import config
import market_data
import strategy

BROAD_STOCK_UNIVERSE = [
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "AVGO", "COST", "JPM",
    "V", "MA", "LLY", "UNH", "HD", "PG", "NFLX", "CRM", "AMD", "PLTR",
    "ORCL", "ABBV", "MRK", "PEP", "KO", "BAC", "WMT", "XOM", "CVX", "GE"
]

BROAD_CRYPTO_PAIRS = {
    "BTC/EUR": "XXBTZEUR",
    "ETH/EUR": "XETHZEUR",
    "SOL/EUR": "SOLEUR",
    "XRP/EUR": "XXRPZEUR",
    "ADA/EUR": "ADAEUR",
    "LINK/EUR": "LINKEUR",
    "DOT/EUR": "DOTEUR",
    "AVAX/EUR": "AVAXEUR",
    "SUI/EUR": "SUIEUR",
    "LTC/EUR": "XLTCZEUR",
}

def _score_dataframe(df: pd.DataFrame) -> tuple[float, dict | None]:
    if df.empty or len(df) < config.SMA_SLOW + 5:
        return -999.0, None
    ind = strategy.add_indicators(df)
    latest = ind.iloc[-1]
    if pd.isna(latest["SMA50"]) or pd.isna(latest["SMA200"]) or pd.isna(latest["ATR"]) or float(latest["ATR"]) <= 0:
        return -999.0, None

    price = float(latest["Close"])
    sma50 = float(latest["SMA50"])
    sma200 = float(latest["SMA200"])
    rsi = float(latest["RSI"])
    atr = float(latest["ATR"])
    vol = float(latest["Volume"])
    vol_sma = float(latest["VOL_SMA"]) if pd.notna(latest["VOL_SMA"]) else 0.0

    # Skal ligge i optrend over både SMA50 og SMA200
    if not (price > sma50 and price > sma200 and sma50 > sma200):
        return -100.0, None

    ret_20 = ((price / float(ind["Close"].iloc[-20])) - 1.0) * 100.0 if len(ind) >= 20 else 0.0
    ret_60 = ((price / float(ind["Close"].iloc[-60])) - 1.0) * 100.0 if len(ind) >= 60 else 0.0
    dist_200 = ((price / sma200) - 1.0) * 100.0

    rsi_score = max(0.0, 20.0 - abs(rsi - 60.0)) if 45.0 <= rsi <= 78.0 else 5.0
    vol_ratio = (vol / vol_sma) if vol_sma > 0 else 1.0
    vol_score = min(20.0, max(0.0, vol_ratio * 12.0))

    score = (
        max(-20.0, min(35.0, ret_60 * 0.8))
        + max(-15.0, min(25.0, ret_20 * 1.0))
        + max(0.0, min(20.0, dist_200 * 0.6))
        + rsi_score
        + vol_score
    )

    sl = price - (config.ATR_STOP_MULTIPLIER * atr)
    vol_ok = (vol >= 0.8 * vol_sma) if vol_sma > 0 else True
    rsi_ok = (config.RSI_BUY_MIN <= rsi <= config.RSI_BUY_MAX)
    can_buy = rsi_ok and vol_ok and (sl > 0)

    ev = {
        "signal": "BUY" if can_buy else "HOLD",
        "reason": "Top-10 optrend & momentum" if can_buy else "Top-10 trend (afventer RSI/volumen)",
        "price": price,
        "sma50": sma50,
        "sma200": sma200,
        "rsi": rsi,
        "atr": atr,
        "stop_loss": sl,
        "take_profit": 0.0,
        "score": round(score, 2),
        "ret_60d_pct": round(ret_60, 2),
    }
    return score, ev

def select_top_10_per_engine(top_n: int = 10) -> tuple[dict, pd.DataFrame]:
    candidates = []
    snapshots = {}

    for name, code in BROAD_CRYPTO_PAIRS.items():
        df = market_data.fetch_crypto_ohlcv(code)
        score, ev = _score_dataframe(df)
        if ev is not None and score > 0:
            candidates.append({
                "Engine": "CRYPTO", "Symbol": name, "Valuta": "EUR",
                "Score": score, "60d afkast (%)": ev["ret_60d_pct"],
                "RSI": round(ev["rsi"], 1), "Signal": ev["signal"],
                "_df": df, "_ev": ev
            })

    for sym in BROAD_STOCK_UNIVERSE:
        df = market_data.fetch_stock_ohlcv(sym, period="2y")
        score, ev = _score_dataframe(df)
        if ev is not None and score > 0:
            candidates.append({
                "Engine": "STOCK", "Symbol": sym, "Valuta": "USD",
                "Score": score, "60d afkast (%)": ev["ret_60d_pct"],
                "RSI": round(ev["rsi"], 1), "Signal": ev["signal"],
                "_df": df, "_ev": ev
            })

    cand_df = pd.DataFrame(candidates)
    if cand_df.empty:
        return {}, pd.DataFrame(columns=["Engine", "Symbol", "Valuta", "Score", "60d afkast (%)", "RSI", "Signal"])

    top_crypto = cand_df[cand_df["Engine"] == "CRYPTO"].sort_values("Score", ascending=False).head(top_n)
    top_stocks = cand_df[cand_df["Engine"] == "STOCK"].sort_values("Score", ascending=False).head(top_n)
    selected = pd.concat([top_crypto, top_stocks], ignore_index=True)

    for _, row in selected.iterrows():
        snapshots[row["Symbol"]] = {
            "engine": row["Engine"],
            "currency": row["Valuta"],
            "df": row["_df"],
            "eval": row["_ev"],
        }

    table_df = selected[["Engine", "Symbol", "Valuta", "Score", "60d afkast (%)", "RSI", "Signal"]].reset_index(drop=True)
    return snapshots, table_df
