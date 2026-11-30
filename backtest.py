import numpy as np
import pandas as pd
import config
import market_data
import strategy
import risk_manager
import universe_scanner

def _calc_rsi_wilder(series: pd.Series, period: int) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))

def _prepare_df(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty or len(df) < config.SMA_SLOW + 5:
        return pd.DataFrame()
    d = df.copy()
    d.index = pd.to_datetime(d.index).tz_localize(None).normalize()
    d = d[~d.index.duplicated(keep="last")].sort_index()
    d = strategy.add_indicators(d)
    d["SMA5"] = d["Close"].rolling(5).mean()
    d["SMA20"] = d["Close"].rolling(20).mean()
    d["STD20"] = d["Close"].rolling(20).std()
    d["BB_UP"] = d["SMA20"] + (2.0 * d["STD20"])
    d["BB_LOW"] = d["SMA20"] - (2.0 * d["STD20"])
    d["KC_UP"] = d["SMA20"] + (1.5 * d["ATR"])
    d["KC_LOW"] = d["SMA20"] - (1.5 * d["ATR"])
    d["SQUEEZE"] = (d["BB_UP"] < d["KC_UP"]) & (d["BB_LOW"] > d["KC_LOW"])
    d["RSI2"] = _calc_rsi_wilder(d["Close"], 2)
    d["MOM45"] = (d["Close"] / d["Close"].shift(45)) - 1.0
    d["DONCHIAN_20"] = d["High"].rolling(20).max().shift(1)
    return d

def _load_datasets(mode: str, selection_mode: str) -> dict:
    datasets = {}
    if selection_mode == "DYNAMISK_TOP10":
        crypto_map = universe_scanner.BROAD_CRYPTO_PAIRS
        stock_list = universe_scanner.BROAD_STOCK_UNIVERSE
    else:
        crypto_map = config.CRYPTO_PAIRS
        stock_list = config.STOCK_SYMBOLS

    if mode in ("ALLE", "KRYPTO"):
        for name, code in crypto_map.items():
            d = _prepare_df(market_data.fetch_crypto_ohlcv(code))
            if not d.empty:
                datasets[name] = {"engine": "CRYPTO", "currency": "EUR", "df": d}
    if mode in ("ALLE", "AKTIER"):
        for sym in stock_list:
            d = _prepare_df(market_data.fetch_stock_ohlcv(sym, period="2y"))
            if not d.empty:
                datasets[sym] = {"engine": "STOCK", "currency": "USD", "df": d}
    return datasets

def _simulate_rsi2_swing(datasets: dict, alloc_pct: float = 0.45, leverage: float = 1.0, cost_mult: float = 1.0) -> dict:
    all_dates = sorted(set().union(*(v["df"].dropna(subset=["SMA200", "RSI2", "SMA5"]).index for v in datasets.values())))
    cash_dkk = config.INITIAL_CAPITAL_DKK
    peak_equity = cash_dkk
    max_dd_dkk = 0.0
    open_positions = {}
    last_prices = {}
    trades = []
    equity_curve = []

    for dt in all_dates:
        closed_today = set()
        for sym in list(open_positions.keys()):
            pos = open_positions[sym]
            df = datasets[sym]["df"]
            if dt not in df.index:
                continue
            row = df.loc[dt]
            price_now = float(row["Close"])
            last_prices[sym] = price_now
            fx = config.FX_RATES_TO_DKK[pos["currency"]]
            pos["days"] += 1

            hit_sl = float(row["Low"]) <= pos["sl"]
            hit_snapback = (price_now >= float(row["SMA5"])) or (pos["days"] >= 8)

            if hit_sl or hit_snapback:
                exit_price = pos["sl"] if hit_sl else price_now
                reason = "STOP_LOSS" if hit_sl else "SMA5_SNAPBACK"
                gross_exit = pos["qty"] * exit_price * fx
                exit_cost = risk_manager.calculate_trade_cost_dkk(pos["engine"], gross_exit) * cost_mult
                total_cost = pos["entry_cost"] + exit_cost
                pnl_dkk = (gross_exit - pos["gross_entry"]) - total_cost
                pnl_pct = (pnl_dkk / pos["margin_used"]) * 100.0 if pos["margin_used"] > 0 else 0.0
                cash_dkk += max(0.0, pos["margin_used"] + pnl_dkk)
                trades.append({
                    "Engine": pos["engine"], "Symbol": sym, "Åbnet": pos["opened_at"].strftime("%Y-%m-%d"),
                    "Lukket": dt.strftime("%Y-%m-%d"), "Antal": pos["qty"],
                    "Købskurs": round(pos["entry_native"], 2), "Salgskurs": round(exit_price, 2),
                    "Valuta": pos["currency"], "Omkostninger (DKK)": round(total_cost, 2),
                    "P/L (DKK)": round(pnl_dkk, 2), "P/L (%)": round(pnl_pct, 2), "Årsag": reason
                })
                del open_positions[sym]
                closed_today.add(sym)

        locked_val = 0.0
        for sym, pos in open_positions.items():
            df = datasets[sym]["df"]
            if dt in df.index:
                last_prices[sym] = float(df.loc[dt]["Close"])
            price_n = last_prices.get(sym, pos["entry_native"])
            fx = config.FX_RATES_TO_DKK[pos["currency"]]
            unrealized = (price_n - pos["entry_native"]) * pos["qty"] * fx
            locked_val += max(0.0, pos["margin_used"] + unrealized)

        equity = max(0.0, cash_dkk + locked_val)
        peak_equity = max(peak_equity, equity)
        max_dd_dkk = max(max_dd_dkk, peak_equity - equity)
        equity_curve.append({"Dato": dt, "Kapital (DKK)": round(equity, 2)})

        if len(open_positions) >= 2 or equity <= 500.0:
            continue

        candidates = []
        for sym, meta in datasets.items():
            if sym in open_positions or sym in closed_today:
                continue
            df = meta["df"]
            if dt not in df.index:
                continue
            row = df.loc[dt]
            if pd.isna(row["SMA200"]) or pd.isna(row["RSI2"]) or pd.isna(row["ATR"]):
                continue
            price = float(row["Close"])
            if price > float(row["SMA200"]) and float(row["RSI2"]) < 10.0:
                candidates.append((float(row["RSI2"]), sym, meta, row))

        candidates.sort(key=lambda x: x[0])
        for _, sym, meta, row in candidates:
            if len(open_positions) >= 2:
                break
            price = float(row["Close"])
            atr = float(row["ATR"])
            fx = config.FX_RATES_TO_DKK[meta["currency"]]
            margin_target = min(cash_dkk * 0.92, equity * alloc_pct)
            if margin_target < 500.0:
                continue
            gross_entry = margin_target * leverage
            qty = round(gross_entry / (price * fx), 6 if meta["engine"] == "CRYPTO" else 4)
            if qty <= 0:
                continue
            gross_entry = qty * price * fx
            margin_used = gross_entry / leverage
            entry_cost = risk_manager.calculate_trade_cost_dkk(meta["engine"], gross_entry) * cost_mult
            if (margin_used + entry_cost) > cash_dkk:
                continue
            cash_dkk -= (margin_used + entry_cost)
            open_positions[sym] = {
                "engine": meta["engine"], "currency": meta["currency"], "qty": qty,
                "entry_native": price, "gross_entry": gross_entry, "margin_used": margin_used,
                "entry_cost": entry_cost, "sl": price - (3.0 * atr), "opened_at": dt, "days": 0
            }
            last_prices[sym] = price

    return _build_result(trades, equity_curve, max_dd_dkk)

def _simulate_momentum_rotation(datasets: dict, top_k: int = 2, rebal_days: int = 14, leverage: float = 1.0, cost_mult: float = 1.0) -> dict:
    all_dates = sorted(set().union(*(v["df"].dropna(subset=["SMA200", "MOM45"]).index for v in datasets.values())))
    cash_dkk = config.INITIAL_CAPITAL_DKK
    peak_equity = cash_dkk
    max_dd_dkk = 0.0
    open_positions = {}
    last_prices = {}
    trades = []
    equity_curve = []

    for idx, dt in enumerate(all_dates):
        # Luk positioner hvis kurs falder under SMA200 eller ved rebalancering
        is_rebal = (idx % rebal_days == 0)
        for sym in list(open_positions.keys()):
            pos = open_positions[sym]
            df = datasets[sym]["df"]
            if dt not in df.index:
                continue
            row = df.loc[dt]
            price_now = float(row["Close"])
            last_prices[sym] = price_now
            if is_rebal or price_now < float(row["SMA200"]):
                fx = config.FX_RATES_TO_DKK[pos["currency"]]
                gross_exit = pos["qty"] * price_now * fx
                exit_cost = risk_manager.calculate_trade_cost_dkk(pos["engine"], gross_exit) * cost_mult
                total_cost = pos["entry_cost"] + exit_cost
                pnl_dkk = (gross_exit - pos["gross_entry"]) - total_cost
                pnl_pct = (pnl_dkk / pos["margin_used"]) * 100.0 if pos["margin_used"] > 0 else 0.0
                cash_dkk += max(0.0, pos["margin_used"] + pnl_dkk)
                trades.append({
                    "Engine": pos["engine"], "Symbol": sym, "Åbnet": pos["opened_at"].strftime("%Y-%m-%d"),
                    "Lukket": dt.strftime("%Y-%m-%d"), "Antal": pos["qty"],
                    "Købskurs": round(pos["entry_native"], 2), "Salgskurs": round(price_now, 2),
                    "Valuta": pos["currency"], "Omkostninger (DKK)": round(total_cost, 2),
                    "P/L (DKK)": round(pnl_dkk, 2), "P/L (%)": round(pnl_pct, 2),
                    "Årsag": "ROTATION_REBAL" if is_rebal else "SMA200_EXIT"
                })
                del open_positions[sym]

        if is_rebal and cash_dkk > 500.0:
            ranked = []
            for sym, meta in datasets.items():
                df = meta["df"]
                if dt not in df.index:
                    continue
                row = df.loc[dt]
                if pd.isna(row["MOM45"]) or pd.isna(row["SMA200"]):
                    continue
                if float(row["Close"]) > float(row["SMA200"]) and float(row["MOM45"]) > 0:
                    ranked.append((float(row["MOM45"]), sym, meta, row))
            ranked.sort(key=lambda x: x[0], reverse=True)
            picks = ranked[:top_k]
            if picks:
                slot_cash = (cash_dkk * 0.96) / len(picks)
                for _, sym, meta, row in picks:
                    price = float(row["Close"])
                    fx = config.FX_RATES_TO_DKK[meta["currency"]]
                    gross_entry = slot_cash * leverage
                    qty = round(gross_entry / (price * fx), 6 if meta["engine"] == "CRYPTO" else 4)
                    if qty <= 0:
                        continue
                    gross_entry = qty * price * fx
                    margin_used = gross_entry / leverage
                    entry_cost = risk_manager.calculate_trade_cost_dkk(meta["engine"], gross_entry) * cost_mult
                    if (margin_used + entry_cost) <= cash_dkk:
                        cash_dkk -= (margin_used + entry_cost)
                        open_positions[sym] = {
                            "engine": meta["engine"], "currency": meta["currency"], "qty": qty,
                            "entry_native": price, "gross_entry": gross_entry, "margin_used": margin_used,
                            "entry_cost": entry_cost, "opened_at": dt
                        }
                        last_prices[sym] = price

        locked_val = 0.0
        for sym, pos in open_positions.items():
            df = datasets[sym]["df"]
            if dt in df.index:
                last_prices[sym] = float(df.loc[dt]["Close"])
            price_n = last_prices.get(sym, pos["entry_native"])
            fx = config.FX_RATES_TO_DKK[pos["currency"]]
            unrealized = (price_n - pos["entry_native"]) * pos["qty"] * fx
            locked_val += max(0.0, pos["margin_used"] + unrealized)

        equity = max(0.0, cash_dkk + locked_val)
        peak_equity = max(peak_equity, equity)
        max_dd_dkk = max(max_dd_dkk, peak_equity - equity)
        equity_curve.append({"Dato": dt, "Kapital (DKK)": round(equity, 2)})

    return _build_result(trades, equity_curve, max_dd_dkk)

def _simulate_squeeze_breakout(datasets: dict, risk_pct: float = 4.0, leverage: float = 2.0, cost_mult: float = 1.0) -> dict:
    all_dates = sorted(set().union(*(v["df"].dropna(subset=["SMA200", "BB_UP", "KC_UP"]).index for v in datasets.values())))
    cash_dkk = config.INITIAL_CAPITAL_DKK
    peak_equity = cash_dkk
    max_dd_dkk = 0.0
    open_positions = {}
    last_prices = {}
    trades = []
    equity_curve = []

    for dt in all_dates:
        closed_today = set()
        for sym in list(open_positions.keys()):
            pos = open_positions[sym]
            df = datasets[sym]["df"]
            if dt not in df.index:
                continue
            row = df.loc[dt]
            last_prices[sym] = float(row["Close"])
            fx = config.FX_RATES_TO_DKK[pos["currency"]]

            if float(row["Low"]) <= pos["sl"]:
                exit_price = pos["sl"]
                reason = "TRAILING_PROFIT" if exit_price > pos["entry_native"] else "STOP_LOSS"
                gross_exit = pos["qty"] * exit_price * fx
                exit_cost = risk_manager.calculate_trade_cost_dkk(pos["engine"], gross_exit) * cost_mult
                total_cost = pos["entry_cost"] + exit_cost
                pnl_dkk = (gross_exit - pos["gross_entry"]) - total_cost
                pnl_pct = (pnl_dkk / pos["margin_used"]) * 100.0 if pos["margin_used"] > 0 else 0.0
                cash_dkk += max(0.0, pos["margin_used"] + pnl_dkk)
                trades.append({
                    "Engine": pos["engine"], "Symbol": sym, "Åbnet": pos["opened_at"].strftime("%Y-%m-%d"),
                    "Lukket": dt.strftime("%Y-%m-%d"), "Antal": pos["qty"],
                    "Købskurs": round(pos["entry_native"], 2), "Salgskurs": round(exit_price, 2),
                    "Valuta": pos["currency"], "Omkostninger (DKK)": round(total_cost, 2),
                    "P/L (DKK)": round(pnl_dkk, 2), "P/L (%)": round(pnl_pct, 2), "Årsag": reason
                })
                del open_positions[sym]
                closed_today.add(sym)
                continue

            if pd.notna(row["ATR"]) and float(row["ATR"]) > 0:
                new_sl = float(row["High"]) - (2.0 * float(row["ATR"]))
                if new_sl > pos["sl"]:
                    pos["sl"] = new_sl

        locked_val = 0.0
        for sym, pos in open_positions.items():
            df = datasets[sym]["df"]
            if dt in df.index:
                last_prices[sym] = float(df.loc[dt]["Close"])
            price_n = last_prices.get(sym, pos["entry_native"])
            fx = config.FX_RATES_TO_DKK[pos["currency"]]
            unrealized = (price_n - pos["entry_native"]) * pos["qty"] * fx
            locked_val += max(0.0, pos["margin_used"] + unrealized)

        equity = max(0.0, cash_dkk + locked_val)
        peak_equity = max(peak_equity, equity)
        max_dd_dkk = max(max_dd_dkk, peak_equity - equity)
        equity_curve.append({"Dato": dt, "Kapital (DKK)": round(equity, 2)})

        if len(open_positions) >= 2 or equity <= 500.0:
            continue

        risk_dkk = equity * (risk_pct / 100.0)
        for sym, meta in datasets.items():
            if sym in open_positions or sym in closed_today or len(open_positions) >= 2:
                continue
            df = meta["df"]
            if dt not in df.index:
                continue
            idx_pos = df.index.get_loc(dt)
            if idx_pos < 5:
                continue
            row = df.iloc[idx_pos]
            recent_squeeze = bool(df["SQUEEZE"].iloc[idx_pos - 5:idx_pos].any())
            price = float(row["Close"])
            atr = float(row["ATR"])
            if recent_squeeze and price > float(row["BB_UP"]) and price > float(row["SMA200"]) and atr > 0:
                sl = price - (2.0 * atr)
                fx = config.FX_RATES_TO_DKK[meta["currency"]]
                risk_unit = (price - sl) * fx
                if risk_unit <= 0:
                    continue
                raw_qty = (risk_dkk * leverage) / risk_unit
                max_qty = (cash_dkk * 0.90 * leverage) / (price * fx)
                qty = round(min(raw_qty, max_qty), 6 if meta["engine"] == "CRYPTO" else 4)
                if qty <= 0:
                    continue
                gross_entry = qty * price * fx
                margin_used = gross_entry / leverage
                entry_cost = risk_manager.calculate_trade_cost_dkk(meta["engine"], gross_entry) * cost_mult
                if (margin_used + entry_cost) <= cash_dkk:
                    cash_dkk -= (margin_used + entry_cost)
                    open_positions[sym] = {
                        "engine": meta["engine"], "currency": meta["currency"], "qty": qty,
                        "entry_native": price, "gross_entry": gross_entry, "margin_used": margin_used,
                        "entry_cost": entry_cost, "sl": sl, "opened_at": dt
                    }
                    last_prices[sym] = price

    return _build_result(trades, equity_curve, max_dd_dkk)

def _build_result(trades: list, equity_curve: list, max_dd_dkk: float) -> dict:
    trades_df = pd.DataFrame(trades)
    equity_df = pd.DataFrame(equity_curve)
    final_eq = equity_df["Kapital (DKK)"].iloc[-1] if not equity_df.empty else config.INITIAL_CAPITAL_DKK
    total_pnl = final_eq - config.INITIAL_CAPITAL_DKK
    win_rate = (trades_df["P/L (DKK)"] > 0).mean() * 100.0 if not trades_df.empty else 0.0
    total_costs = trades_df["Omkostninger (DKK)"].sum() if not trades_df.empty else 0.0
    gross_win = trades_df.loc[trades_df["P/L (DKK)"] > 0, "P/L (DKK)"].sum() if not trades_df.empty else 0.0
    gross_loss = abs(trades_df.loc[trades_df["P/L (DKK)"] < 0, "P/L (DKK)"].sum()) if not trades_df.empty else 0.0
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (gross_win if gross_win > 0 else 0.0)
    return {
        "summary": {
            "final_equity": round(final_eq, 2),
            "total_pnl": round(total_pnl, 2),
            "return_pct": round((total_pnl / config.INITIAL_CAPITAL_DKK) * 100.0, 2),
            "total_trades": len(trades_df),
            "win_rate": round(win_rate, 1),
            "profit_factor": round(profit_factor, 2),
            "max_drawdown_dkk": round(max_dd_dkk, 2),
            "total_costs_dkk": round(total_costs, 2),
        },
        "trades_df": trades_df,
        "equity_df": equity_df,
    }

def run_backtest(mode: str = "ALLE", selection_mode: str = "FAST_LISTE", strategy_variant: str = "MOMENTUM_ROT_2X") -> dict:
    datasets = _load_datasets(mode, selection_mode)
    if not datasets:
        return {"error": "Kunne ikke hente historiske data."}
    if strategy_variant == "RSI2_SWING_1X":
        return _simulate_rsi2_swing(datasets, alloc_pct=0.45, leverage=1.0, cost_mult=1.0)
    if strategy_variant == "RSI2_SWING_2X":
        return _simulate_rsi2_swing(datasets, alloc_pct=0.45, leverage=2.0, cost_mult=0.5)
    if strategy_variant == "MOMENTUM_ROT_1X":
        return _simulate_momentum_rotation(datasets, top_k=2, rebal_days=14, leverage=1.0, cost_mult=1.0)
    if strategy_variant == "MOMENTUM_ROT_2X":
        return _simulate_momentum_rotation(datasets, top_k=2, rebal_days=14, leverage=2.0, cost_mult=0.5)
    return _simulate_squeeze_breakout(datasets, risk_pct=4.0, leverage=2.0, cost_mult=0.5)

def run_scenario_matrix(mode: str = "ALLE", selection_mode: str = "FAST_LISTE") -> pd.DataFrame:
    datasets = _load_datasets(mode, selection_mode)
    if not datasets:
        return pd.DataFrame()

    tests = [
        ("1. RSI(2) Pullback Swing (1x Spot | Standard gebyr)", _simulate_rsi2_swing(datasets, 0.45, 1.0, 1.0)),
        ("2. RSI(2) Pullback Swing (2x Gearing | Lav gebyr)", _simulate_rsi2_swing(datasets, 0.45, 2.0, 0.5)),
        ("3. Momentum Rotation Top-2 (1x Spot | Hver 14. dag)", _simulate_momentum_rotation(datasets, 2, 14, 1.0, 1.0)),
        ("4. Momentum Rotation Top-2 (2x Gearing | Lav gebyr)", _simulate_momentum_rotation(datasets, 2, 14, 2.0, 0.5)),
        ("5. Momentum Rotation Top-1 (2x Gearing | Koncentreret)", _simulate_momentum_rotation(datasets, 1, 14, 2.0, 0.5)),
        ("6. Volatility Squeeze Breakout (2x Gearing | 4% Comp.)", _simulate_squeeze_breakout(datasets, 4.0, 2.0, 0.5)),
    ]

    rows = []
    for label, res in tests:
        s = res["summary"]
        rows.append({
            "Strategikoncept": label,
            "Slutkapital (DKK)": s["final_equity"],
            "Netto P/L (DKK)": s["total_pnl"],
            "Afkast (%)": s["return_pct"],
            "Handler": s["total_trades"],
            "Win-rate (%)": s["win_rate"],
            "Profit Factor": s["profit_factor"],
            "Maks. Drawdown (DKK)": s["max_drawdown_dkk"],
            "Omkostninger (DKK)": s["total_costs_dkk"],
        })
    return pd.DataFrame(rows)
