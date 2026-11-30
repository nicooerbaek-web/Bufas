import numpy as np
import pandas as pd
import config

def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    data = df.copy()
    data["SMA50"] = data["Close"].rolling(window=config.SMA_FAST).mean()
    data["SMA200"] = data["Close"].rolling(window=config.SMA_SLOW).mean()
    delta = data["Close"].diff()
    avg_gain = delta.clip(lower=0.0).rolling(window=config.RSI_PERIOD).mean()
    avg_loss = (-delta.clip(upper=0.0)).rolling(window=config.RSI_PERIOD).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    data["RSI"] = (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)
    tr = pd.concat([data["High"] - data["Low"], (data["High"] - data["Close"].shift()).abs(), (data["Low"] - data["Close"].shift()).abs()], axis=1).max(axis=1)
    data["ATR"] = tr.rolling(window=config.ATR_PERIOD).mean()
    data["VOL_SMA"] = data["Volume"].rolling(window=config.VOL_SMA_PERIOD).mean()
    return data

def evaluate_signal(df: pd.DataFrame) -> dict:
    if df.empty or len(df) < config.SMA_SLOW + 5:
        return {"signal": "HOLD", "reason": "For få historiske data til SMA200", "price": 0.0, "sma50": None, "sma200": None, "rsi": None, "atr": None, "stop_loss": 0.0, "take_profit": 0.0}
    latest = add_indicators(df).iloc[-1]
    price, sma50, sma200 = float(latest["Close"]), float(latest["SMA50"]), float(latest["SMA200"])
    rsi, atr, vol = float(latest["RSI"]), float(latest["ATR"]), float(latest["Volume"])
    vol_sma = float(latest["VOL_SMA"]) if pd.notna(latest["VOL_SMA"]) else 0.0
    stop_loss = price - (config.ATR_STOP_MULTIPLIER * atr)
    take_profit = price + (config.ATR_TAKE_PROFIT_MULTIPLIER * atr)
    if (price > sma50) and (price > sma200) and (sma50 > sma200) and (config.RSI_BUY_MIN <= rsi <= config.RSI_BUY_MAX) and (vol >= 0.8 * vol_sma if vol_sma > 0 else True) and stop_loss > 0:
        return {"signal": "BUY", "reason": "Optrend, sund RSI og volumen", "price": price, "sma50": sma50, "sma200": sma200, "rsi": rsi, "atr": atr, "stop_loss": stop_loss, "take_profit": take_profit}
    if price < sma50:
        return {"signal": "SELL", "reason": "Trendbrud: Kurs under SMA50", "price": price, "sma50": sma50, "sma200": sma200, "rsi": rsi, "atr": atr, "stop_loss": stop_loss, "take_profit": take_profit}
    return {"signal": "HOLD", "reason": "Ingen fuld opfyldelse af regler", "price": price, "sma50": sma50, "sma200": sma200, "rsi": rsi, "atr": atr, "stop_loss": stop_loss, "take_profit": take_profit}
