import requests
import pandas as pd
import yfinance as yf
import config

KRAKEN_BASE_URL = "https://api.kraken.com/0/public"

def check_kraken_pairs_availability() -> dict:
    availability = {}
    try:
        resp = requests.get(f"{KRAKEN_BASE_URL}/AssetPairs", timeout=10)
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            return {k: False for k in config.CRYPTO_PAIRS}
        available_pairs = data.get("result", {})
        for display_name, kraken_code in config.CRYPTO_PAIRS.items():
            availability[display_name] = kraken_code in available_pairs
    except Exception:
        availability = {k: False for k in config.CRYPTO_PAIRS}
    return availability

def fetch_crypto_ohlcv(kraken_pair: str, interval: int = 1440) -> pd.DataFrame:
    try:
        resp = requests.get(f"{KRAKEN_BASE_URL}/OHLC", params={"pair": kraken_pair, "interval": interval}, timeout=15)
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("error"):
            return pd.DataFrame()
        result = payload.get("result", {})
        pair_key = next((k for k in result.keys() if k != "last"), None)
        if not pair_key:
            return pd.DataFrame()
        df = pd.DataFrame(result[pair_key], columns=["timestamp", "Open", "High", "Low", "Close", "vwap", "Volume", "count"])
        df["Date"] = pd.to_datetime(df["timestamp"], unit="s")
        for col in ["Open", "High", "Low", "Close", "Volume"]:
            df[col] = df[col].astype(float)
        return df.set_index("Date")[["Open", "High", "Low", "Close", "Volume"]].sort_index()
    except Exception:
        return pd.DataFrame()

def fetch_stock_ohlcv(symbol: str, period: str = "2y") -> pd.DataFrame:
    try:
        df = yf.Ticker(symbol).history(period=period, interval="1d")
        if df.empty:
            return pd.DataFrame()
        return df[["Open", "High", "Low", "Close", "Volume"]].dropna().sort_index()
    except Exception:
        return pd.DataFrame()
