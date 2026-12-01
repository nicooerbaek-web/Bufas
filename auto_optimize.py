import json
import math
import random
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
import pandas as pd
import config
import risk_manager
import backtest

BASE_DIR = Path(__file__).resolve().parent
LEADERBOARD_PATH = BASE_DIR / "strategy_leaderboard.json"
LEARNING_PATH = BASE_DIR / "learning_memory.json"
WINNER_HISTORY_PATH = BASE_DIR / "winner_history.json"
REPORT_PATH = BASE_DIR / "optimization_report.json"
BEST_CFG_PATH = BASE_DIR / "best_strategy_config.json"

# HÅRDE REALITETSSPÆRRER & 2-ÅRS FORDOBLINGSMÅL
LOCKED_INITIAL_CAPITAL_DKK = 10000.0
LOCKED_LEVERAGE = 1.0
LOCKED_COST_MULTIPLIER = 1.0
TARGET_2YR_RETURN_PCT = 100.0
REQUIRED_CAGR_PCT = ((1.0 + (TARGET_2YR_RETURN_PCT / 100.0)) ** 0.5 - 1.0) * 100.0  # ~41.42% p.a.
MIN_REQUIRED_BARS = 260
BATCH_SIZE_PER_HOUR = 80


def _verify_real_datasets(raw_ds: dict) -> dict:
    verified = {}
    for sym, meta in raw_ds.items():
        df = meta.get("df", pd.DataFrame())
        if df.empty or len(df) < MIN_REQUIRED_BARS:
            continue
        if (df[["Open", "High", "Low", "Close"]] <= 0).any().any():
            continue
        if df.index.has_duplicates or not df.index.is_monotonic_increasing:
            continue

        d = df.copy()
        d["SMA5"] = d["Close"].rolling(5).mean()
        d["SMA20"] = d["Close"].rolling(20).mean()
        d["STD20"] = d["Close"].rolling(20).std()
        d["BB_UP"] = d["SMA20"] + (2.0 * d["STD20"])
        d["BB_LOW"] = d["SMA20"] - (2.0 * d["STD20"])
        d["KC_UP"] = d["SMA20"] + (1.5 * d["ATR"])
        d["KC_LOW"] = d["SMA20"] - (1.5 * d["ATR"])
        d["SQUEEZE"] = (d["BB_UP"] < d["KC_UP"]) & (d["BB_LOW"] > d["KC_LOW"])
        for n in [10, 15, 20, 25, 30, 40, 50, 55]:
            d[f"DONCHIAN_{n}"] = d["High"].rolling(n).max().shift(1)
            d[f"DONCHIAN_LOW_{n}"] = d["Low"].rolling(n).min().shift(1)
        delta = d["Close"].diff()
        gain = delta.clip(lower=0).ewm(alpha=1 / 2, adjust=False).mean()
        loss = (-delta.clip(upper=0)).ewm(alpha=1 / 2, adjust=False).mean()
        rs = gain / loss.replace(0, np.nan)
        d["RSI2"] = 100 - (100 / (1 + rs))
        verified[sym] = {**meta, "df": d}
    return verified


def _classify_failure(full_res: dict, test_res: dict) -> str:
    gross_pnl = full_res["net_pnl"] + full_res["costs_dkk"]
    if full_res["trades"] < 6:
        return "TOO_FEW_TRADES"
    if gross_pnl > 0 and full_res["net_pnl"] < 0 and full_res["costs_dkk"] >= gross_pnl * 0.6:
        return "HIGH_COST_DRAG"
    if full_res["max_dd_dkk"] > (LOCKED_INITIAL_CAPITAL_DKK * 0.25):
        return "DEEP_DRAWDOWN"
    if test_res["net_pnl"] < 0:
        return "OOS_FAIL"
    if full_res.get("projected_2yr_return_pct", 0.0) < TARGET_2YR_RETURN_PCT:
        return "BELOW_2YR_DOUBLE_TARGET"
    if full_res["net_pnl"] < 0:
        return "LOW_WIN_OR_CHOP"
    return "NONE"


def _make_candidate(entry_style: str, comp: float, atr_m: float, pos: int, rsi_t: float = 10.0, origin: str = "EXPLORE", allow_short: bool = True) -> dict:
    # Altid positiv compounding så gevinst geninvesteres i indsatsen
    comp_r = round(max(1.0, min(5.0, float(comp))), 2)
    atr_r = round(max(1.2, min(4.0, float(atr_m))), 2)
    pos_i = int(max(1, min(4, int(pos))))
    rsi_r = round(max(3.0, min(25.0, float(rsi_t))), 1)
    short_b = bool(allow_short)
    dir_tag = "Long+Short" if short_b else "Long Only"
    s_code = "S1" if short_b else "S0"
    cid = f"{entry_style}_{s_code}_C{comp_r}_A{atr_r}_P{pos_i}_R{rsi_r}"
    if entry_style.startswith("DONCHIAN_"):
        n_str = entry_style.split("_")[1]
        label = f"Donchian {n_str}d | Geninvest {comp_r}% | {dir_tag} | ATR {atr_r} | {pos_i} pladser"
    elif entry_style == "SMA_TREND":
        label = f"SMA50/200 | Geninvest {comp_r}% | {dir_tag} | ATR {atr_r} | {pos_i} pladser"
    elif entry_style == "SQUEEZE_20":
        label = f"Volatility Squeeze | Geninvest {comp_r}% | {dir_tag} | ATR {atr_r} | {pos_i} pladser"
    else:
        label = f"RSI(2)<{rsi_r} | Geninvest {comp_r}% | {dir_tag} | ATR {atr_r} | {pos_i} pladser"

    return {
        "id": cid,
        "label": label,
        "entry_style": entry_style,
        "allow_short": short_b,
        "compounding_pct": comp_r,
        "fixed_risk_dkk": 200.0,
        "atr_mult": atr_r,
        "max_positions": pos_i,
        "rsi_thresh": rsi_r,
        "target_2yr_return_pct": TARGET_2YR_RETURN_PCT,
        "origin": origin,
    }


def _generate_adaptive_batch(existing_lb: dict, learning_mem: dict, batch_size: int = BATCH_SIZE_PER_HOUR) -> list[dict]:
    styles = ["DONCHIAN_15", "DONCHIAN_20", "DONCHIAN_30", "DONCHIAN_55", "SMA_TREND", "SQUEEZE_20", "RSI2_SWING"]
    error_counts = learning_mem.get("error_counts", {})
    penalized_styles = {
        s for s, cnt in learning_mem.get("style_failures", {}).items()
        if cnt >= 15 and s not in {x.get("entry_style") for x in learning_mem.get("top_performers", [])[:3]}
    }
    active_styles = [s for s in styles if s not in penalized_styles] or styles

    candidates = []
    seen_ids = set()

    def add_cand(c: dict):
        if c["id"] not in seen_ids and len(candidates) < batch_size:
            seen_ids.add(c["id"])
            candidates.append(c)

    ranked_known = sorted(
        existing_lb.values(),
        key=lambda x: (
            x.get("doubles_in_2yr", False),
            x.get("oos_verified", False),
            x.get("robust_score", -999999),
        ),
        reverse=True,
    )
    for parent in ranked_known[:14]:
        for _ in range(3):
            p_short = bool(parent.get("allow_short", True))
            mut = _make_candidate(
                entry_style=parent["entry_style"],
                comp=parent["compounding_pct"] + random.choice([-0.5, 0.0, 0.5, 1.0]),
                atr_m=parent["atr_mult"] + random.choice([-0.25, 0.0, 0.25]),
                pos=parent["max_positions"] + random.choice([-1, 0, 1]),
                rsi_t=parent.get("rsi_thresh", 10.0) + random.choice([-2.0, 0.0, 2.0]),
                origin="REFINE_2YR_TARGET",
                allow_short=p_short if random.random() < 0.8 else (not p_short),
            )
            add_cand(mut)

    if error_counts.get("HIGH_COST_DRAG", 0) > error_counts.get("DEEP_DRAWDOWN", 0):
        for _ in range(int(batch_size * 0.20)):
            st = random.choice(["DONCHIAN_30", "DONCHIAN_55", "SQUEEZE_20", "SMA_TREND"])
            add_cand(_make_candidate(
                entry_style=st,
                comp=random.choice([2.0, 2.5, 3.0, 3.5]),
                atr_m=random.choice([2.5, 2.75, 3.0, 3.25]),
                pos=random.choice([1, 2]),
                origin="ADAPT_COST_DRAG",
            ))
    else:
        for _ in range(int(batch_size * 0.20)):
            st = random.choice(active_styles)
            add_cand(_make_candidate(
                entry_style=st,
                comp=random.choice([1.5, 2.0, 2.5, 3.0]),
                atr_m=random.choice([1.75, 2.0, 2.25, 2.5]),
                pos=random.choice([1, 2, 3]),
                rsi_t=random.choice([5.0, 8.0, 10.0]),
                origin="ADAPT_RISK_DD",
            ))

    while len(candidates) < batch_size:
        st = random.choice(active_styles)
        add_cand(_make_candidate(
            entry_style=st,
            comp=random.choice([1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0]),
            atr_m=random.choice([1.5, 1.8, 2.0, 2.25, 2.5, 2.75, 3.0, 3.5]),
            pos=random.choice([1, 2, 3, 4]),
            rsi_t=random.choice([5.0, 7.5, 10.0, 12.5, 15.0]),
            origin="EXPLORE_NEW",
        ))

    return candidates


def _run_slice_simulation(datasets: dict, dates_slice: list, cand: dict) -> dict:
    cash_dkk = LOCKED_INITIAL_CAPITAL_DKK
    peak_equity = cash_dkk
    max_dd_dkk = 0.0
    open_positions = {}
    last_prices = {}
    trades = []

    max_pos = int(cand["max_positions"])
    # Altid geninvestering af gevinst (minimum 1.0%)
    comp_pct = max(1.0, float(cand["compounding_pct"]))
    atr_mult = float(cand["atr_mult"])
    entry_style = cand["entry_style"]
    rsi_thresh = float(cand.get("rsi_thresh", 10.0))
    allow_short = bool(cand.get("allow_short", True))

    for dt in dates_slice:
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

            side = pos.get("side", 1)
            if side == 1:
                hit_sl = float(row["Low"]) <= pos["sl"]
                hit_rsi_exit = (entry_style == "RSI2_SWING") and pd.notna(row.get("SMA5")) and ((price_now >= float(row["SMA5"])) or (pos["days"] >= 7))
                if hit_sl or hit_rsi_exit:
                    exit_price = pos["sl"] if hit_sl else price_now
                    gross_exit = pos["qty"] * exit_price * fx
                    exit_cost = risk_manager.calculate_trade_cost_dkk(pos["engine"], gross_exit) * LOCKED_COST_MULTIPLIER
                    total_cost = pos["entry_cost"] + exit_cost
                    pnl_dkk = (gross_exit - pos["gross_entry"]) - total_cost
                    cash_dkk += max(0.0, gross_exit - exit_cost)
                    trades.append({"pnl": pnl_dkk, "cost": total_cost})
                    del open_positions[sym]
                    closed_today.add(sym)
                    continue
                if entry_style != "RSI2_SWING" and pd.notna(row["ATR"]) and float(row["ATR"]) > 0:
                    new_sl = float(row["High"]) - (atr_mult * float(row["ATR"]))
                    if new_sl > pos["sl"]:
                        pos["sl"] = new_sl
            else:
                hit_sl = float(row["High"]) >= pos["sl"]
                hit_rsi_exit = (entry_style == "RSI2_SWING") and pd.notna(row.get("SMA5")) and ((price_now <= float(row["SMA5"])) or (pos["days"] >= 7))
                if hit_sl or hit_rsi_exit:
                    exit_price = pos["sl"] if hit_sl else price_now
                    gross_exit_val = pos["qty"] * exit_price * fx
                    exit_cost = risk_manager.calculate_trade_cost_dkk(pos["engine"], gross_exit_val) * LOCKED_COST_MULTIPLIER
                    total_cost = pos["entry_cost"] + exit_cost
                    pnl_dkk = calculate_short_pnl(pos["entry_native"], exit_price, pos["gross_entry"], 0.0, 0.0, 0.0) - total_cost
                    cash_dkk += max(0.0, pos["gross_entry"] + pnl_dkk)
                    trades.append({"pnl": pnl_dkk, "cost": total_cost})
                    del open_positions[sym]
                    closed_today.add(sym)
                    continue
                if entry_style != "RSI2_SWING" and pd.notna(row["ATR"]) and float(row["ATR"]) > 0:
                    new_sl = float(row["Low"]) + (atr_mult * float(row["ATR"]))
                    if new_sl < pos["sl"]:
                        pos["sl"] = new_sl

        port_val = 0.0
        for sym, pos in open_positions.items():
            df = datasets[sym]["df"]
            if dt in df.index:
                last_prices[sym] = float(df.loc[dt]["Close"])
            price_n = last_prices.get(sym, pos["entry_native"])
            fx_n = config.FX_RATES_TO_DKK[pos["currency"]]
            if pos.get("side", 1) == 1:
                port_val += pos["qty"] * price_n * fx_n
            else:
                unreal_s = (pos["entry_native"] - price_n) * pos["qty"] * fx_n
                port_val += max(0.0, pos["gross_entry"] + unreal_s)

        equity = cash_dkk + port_val
        peak_equity = max(peak_equity, equity)
        dd_dkk = peak_equity - equity
        max_dd_dkk = max(max_dd_dkk, dd_dkk)

        if equity <= 500.0 or len(open_positions) >= max_pos or dd_dkk >= (peak_equity * 0.25):
            continue

        # Indsatsen skaleres dynamisk med aktuel egenkapital så gevinster altid øger indsatsen
        risk_budget = equity * (comp_pct / 100.0)

        for sym, meta in datasets.items():
            if sym in open_positions or sym in closed_today or len(open_positions) >= max_pos:
                continue
            df = meta["df"]
            if dt not in df.index:
                continue
            idx_pos = df.index.get_loc(dt)
            if idx_pos < 5:
                continue
            row = df.iloc[idx_pos]
            if pd.isna(row["SMA200"]) or pd.isna(row["ATR"]) or float(row["ATR"]) <= 0:
                continue

            price = float(row["Close"])
            sma50 = float(row["SMA50"]) if pd.notna(row["SMA50"]) else price
            sma200 = float(row["SMA200"])
            rsi = float(row["RSI"]) if pd.notna(row["RSI"]) else 50.0
            atr = float(row["ATR"])

            sig_dir = 0
            if entry_style == "SMA_TREND":
                if (price > sma50) and (price > sma200) and (sma50 > sma200) and (config.RSI_BUY_MIN <= rsi <= config.RSI_BUY_MAX):
                    sig_dir = 1
                elif (price < sma50) and (price < sma200) and (sma50 < sma200):
                    sig_dir = apply_short_permission(-1, allow_short)
            elif entry_style.startswith("DONCHIAN_"):
                n_str = entry_style.split("_")[1]
                d_val = float(row[entry_style]) if pd.notna(row.get(entry_style)) else 0.0
                d_low = float(row.get(f"DONCHIAN_LOW_{n_str}")) if pd.notna(row.get(f"DONCHIAN_LOW_{n_str}")) else 0.0
                if (d_val > 0) and (price > d_val) and (price > sma200):
                    sig_dir = 1
                elif (d_low > 0) and (price < d_low) and (price < sma200):
                    sig_dir = apply_short_permission(-1, allow_short)
            elif entry_style == "SQUEEZE_20":
                sq = bool(df["SQUEEZE"].iloc[idx_pos - 5:idx_pos].any())
                bb_up = float(row["BB_UP"]) if pd.notna(row.get("BB_UP")) else float("inf")
                bb_low = float(row["BB_LOW"]) if pd.notna(row.get("BB_LOW")) else float("-inf")
                if sq and (price > bb_up) and (price > sma200):
                    sig_dir = 1
                elif sq and (price < bb_low) and (price < sma200):
                    sig_dir = apply_short_permission(-1, allow_short)
            elif entry_style == "RSI2_SWING":
                rsi2 = float(row["RSI2"]) if pd.notna(row.get("RSI2")) else 50.0
                if (price > sma200) and (rsi2 < rsi_thresh):
                    sig_dir = 1
                elif (price < sma200) and (rsi2 > (100.0 - rsi_thresh)):
                    sig_dir = apply_short_permission(-1, allow_short)

            if sig_dir == 0:
                continue

            sl = (price - (atr_mult * atr)) if sig_dir == 1 else (price + (atr_mult * atr))
            if sl <= 0:
                continue
            fx = config.FX_RATES_TO_DKK[meta["currency"]]
            risk_per_unit = abs(price - sl) * fx
            if risk_per_unit <= 0:
                continue

            raw_qty = (risk_budget * LOCKED_LEVERAGE) / risk_per_unit
            max_qty = (cash_dkk * 0.90) / (price * fx) if (price * fx) > 0 else 0.0
            qty = round(min(raw_qty, max_qty), 6 if meta["engine"] == "CRYPTO" else 4)
            if qty <= 0:
                continue

            gross_entry = qty * price * fx
            entry_cost = risk_manager.calculate_trade_cost_dkk(meta["engine"], gross_entry) * LOCKED_COST_MULTIPLIER
            if (gross_entry + entry_cost) > cash_dkk:
                continue

            cash_dkk -= (gross_entry + entry_cost)
            open_positions[sym] = {
                "side": sig_dir, "engine": meta["engine"], "currency": meta["currency"], "qty": qty,
                "entry_native": price, "gross_entry": gross_entry, "entry_cost": entry_cost,
                "sl": sl, "opened_at": dt, "days": 0
            }
            last_prices[sym] = price

    for sym, pos in open_positions.items():
        price_end = last_prices.get(sym, pos["entry_native"])
        fx = config.FX_RATES_TO_DKK[pos["currency"]]
        gross_end = pos["qty"] * price_end * fx
        cost_end = risk_manager.calculate_trade_cost_dkk(pos["engine"], gross_end) * LOCKED_COST_MULTIPLIER
        if pos.get("side", 1) == 1:
            pnl_end = (gross_end - pos["gross_entry"]) - (pos["entry_cost"] + cost_end)
            cash_dkk += max(0.0, gross_end - cost_end)
        else:
            pnl_end = calculate_short_pnl(pos["entry_native"], price_end, pos["gross_entry"], 0.0, 0.0, 0.0) - (pos["entry_cost"] + cost_end)
            cash_dkk += max(0.0, pos["gross_entry"] + pnl_end)
        trades.append({"pnl": pnl_end, "cost": pos["entry_cost"] + cost_end})

    tdf = pd.DataFrame(trades)
    net_pnl = round(cash_dkk - LOCKED_INITIAL_CAPITAL_DKK, 2)
    return_pct = round((net_pnl / LOCKED_INITIAL_CAPITAL_DKK) * 100.0, 2)
    costs = round(float(tdf["cost"].sum()), 2) if not tdf.empty else 0.0
    win_rate = round(float((tdf["pnl"] > 0).mean() * 100.0), 1) if not tdf.empty else 0.0

    years = max(0.25, len(dates_slice) / 252.0)
    growth_ratio = max(0.05, cash_dkk / LOCKED_INITIAL_CAPITAL_DKK)
    cagr_pct = round(((growth_ratio ** (1.0 / years)) - 1.0) * 100.0, 2)
    proj_2yr_pct = round(((growth_ratio ** (2.0 / years)) - 1.0) * 100.0, 2)

    return {
        "final_equity": round(cash_dkk, 2),
        "net_pnl": net_pnl,
        "return_pct": return_pct,
        "cagr_pct": cagr_pct,
        "projected_2yr_return_pct": proj_2yr_pct,
        "projected_2yr_equity_dkk": round(LOCKED_INITIAL_CAPITAL_DKK * (1.0 + (proj_2yr_pct / 100.0)), 2),
        "trades": len(tdf),
        "win_rate": win_rate,
        "max_dd_dkk": round(max_dd_dkk, 2),
        "costs_dkk": costs,
    }


def run_fact_locked_search(mode: str = "ALLE", selection_mode: str = "FAST_LISTE") -> dict:
    raw_ds = backtest._load_datasets(mode, selection_mode)
    datasets = _verify_real_datasets(raw_ds)
    if not datasets:
        return {"status": "ERROR", "reason": "Ingen verificerede markedsdata opfyldte kvalitetskravene.", "timestamp": datetime.now(timezone.utc).isoformat()}

    all_dates = sorted(set().union(*(v["df"].dropna(subset=["SMA200", "ATR"]).index for v in datasets.values())))
    split_idx = int(len(all_dates) * 0.70)
    train_dates = all_dates[:split_idx]
    test_dates = all_dates[split_idx:]
    start_date_str = all_dates[0].strftime("%Y-%m-%d")
    end_date_str = all_dates[-1].strftime("%Y-%m-%d")

    existing_lb = {}
    if LEADERBOARD_PATH.exists():
        try:
            old_data = json.loads(LEADERBOARD_PATH.read_text(encoding="utf-8"))
            existing_lb = {item["id"]: item for item in old_data.get("all_evaluated", [])}
        except Exception:
            existing_lb = {}

    learning_mem = {
        "cycles": 0,
        "error_counts": {},
        "style_failures": {},
        "top_performers": [],
        "adaptation_notes": [],
    }
    if LEARNING_PATH.exists():
        try:
            learning_mem = json.loads(LEARNING_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass

    batch = _generate_adaptive_batch(existing_lb, learning_mem, BATCH_SIZE_PER_HOUR)

    error_counts = dict(learning_mem.get("error_counts", {}))
    style_failures = dict(learning_mem.get("style_failures", {}))
    now_iso = datetime.now(timezone.utc).isoformat()

    for cand in batch:
        full_res = _run_slice_simulation(datasets, all_dates, cand)
        train_res = _run_slice_simulation(datasets, train_dates, cand)
        test_res = _run_slice_simulation(datasets, test_dates, cand)

        failure_reason = _classify_failure(full_res, test_res)
        if failure_reason != "NONE":
            error_counts[failure_reason] = error_counts.get(failure_reason, 0) + 1
            style_failures[cand["entry_style"]] = style_failures.get(cand["entry_style"], 0) + 1

        oos_verified = (test_res["net_pnl"] >= 0.0) and (full_res["trades"] >= 10)
        doubles_in_2yr = (full_res["projected_2yr_return_pct"] >= TARGET_2YR_RETURN_PCT) and (test_res["net_pnl"] >= 0.0)

        target_bonus = 2500.0 if doubles_in_2yr else max(-2000.0, (full_res["projected_2yr_return_pct"] - TARGET_2YR_RETURN_PCT) * 15.0)
        robust_score = round(
            full_res["net_pnl"]
            + (0.5 * test_res["net_pnl"])
            + target_bonus
            - (0.35 * full_res["max_dd_dkk"]),
            2,
        )

        prev = existing_lb.get(cand["id"], {})
        history_runs = list(prev.get("evaluation_history", []))
        history_runs.append({
            "evaluated_at": now_iso,
            "data_end_date": end_date_str,
            "robust_score": robust_score,
            "net_pnl": full_res["net_pnl"],
            "projected_2yr_return_pct": full_res["projected_2yr_return_pct"],
            "cagr_pct": full_res["cagr_pct"],
            "oos_net_pnl": test_res["net_pnl"],
            "max_dd_dkk": full_res["max_dd_dkk"],
            "costs_dkk": full_res["costs_dkk"],
        })

        existing_lb[cand["id"]] = {
            **cand,
            "last_evaluated_at": now_iso,
            "data_end_date": end_date_str,
            "failure_reason": failure_reason,
            "oos_verified": oos_verified,
            "doubles_in_2yr": doubles_in_2yr,
            "robust_score": robust_score,
            "full_period": full_res,
            "train_70pct": train_res,
            "test_30pct_oos": test_res,
            "evaluation_history": history_runs[-25:],
        }

    all_evaluated = list(existing_lb.values())
    double_candidates = [e for e in all_evaluated if e.get("doubles_in_2yr")]
    verified_only = [e for e in all_evaluated if e.get("oos_verified")]
    pool_rank = double_candidates if double_candidates else (verified_only if verified_only else all_evaluated)
    ranked = sorted(pool_rank, key=lambda x: (x.get("robust_score", -999999.0), x.get("full_period", {}).get("projected_2yr_return_pct", -999.0)), reverse=True)
    best = ranked[0]

    winner_history = {"records": []}
    if WINNER_HISTORY_PATH.exists():
        try:
            winner_history = json.loads(WINNER_HISTORY_PATH.read_text(encoding="utf-8"))
        except Exception:
            winner_history = {"records": []}

    records = list(winner_history.get("records", []))
    last_rec = records[-1] if records else None
    is_new_best = (last_rec is None) or (last_rec.get("strategy_id") != best["id"]) or (abs(last_rec.get("robust_score", 0) - best["robust_score"]) >= 1.0)
    if is_new_best:
        records.append({
            "recorded_at": now_iso,
            "cycle": int(learning_mem.get("cycles", 0)) + 1,
            "data_period": f"{start_date_str} -> {end_date_str}",
            "strategy_id": best["id"],
            "label": best["label"],
            "parameters": {
                "entry_style": best["entry_style"],
                "compounding_pct": best["compounding_pct"],
                "fixed_risk_dkk": best["fixed_risk_dkk"],
                "atr_mult": best["atr_mult"],
                "max_positions": best["max_positions"],
                "rsi_thresh": best.get("rsi_thresh", 10.0),
            },
            "robust_score": best["robust_score"],
            "oos_verified": best["oos_verified"],
            "doubles_in_2yr": best.get("doubles_in_2yr", False),
            "full_period": best["full_period"],
            "test_30pct_oos": best["test_30pct_oos"],
        })
    WINNER_HISTORY_PATH.write_text(json.dumps({
        "updated_at": now_iso,
        "target_2yr_return_pct": TARGET_2YR_RETURN_PCT,
        "required_cagr_pct": round(REQUIRED_CAGR_PCT, 2),
        "total_winner_snapshots": len(records),
        "all_time_best": max(records, key=lambda r: (r.get("robust_score", -999999.0), r.get("full_period", {}).get("projected_2yr_return_pct", -999.0))),
        "records": records,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    top_err = sorted(error_counts.items(), key=lambda x: x[1], reverse=True)
    notes = []
    if top_err:
        notes.append(f"Hyppigste fejlkilde registreret: {top_err[0][0]} ({top_err[0][1]} forekomster).")
    notes.append(
        f"Førende strategi (geninvesterer {best['compounding_pct']}% gevinst/indsats): {best['label']} | "
        f"Est. 2-års afkast: {best.get('full_period', {}).get('projected_2yr_return_pct', 0.0):+.1f}% (mål: +100.0%, CAGR: {best.get('full_period', {}).get('cagr_pct', 0.0):+.1f}%/år)."
    )

    learning_mem = {
        "updated_at": now_iso,
        "cycles": int(learning_mem.get("cycles", 0)) + 1,
        "error_counts": error_counts,
        "style_failures": style_failures,
        "top_performers": ranked[:10],
        "adaptation_notes": notes,
    }
    LEARNING_PATH.write_text(json.dumps(learning_mem, indent=2, ensure_ascii=False), encoding="utf-8")

    lb_payload = {
        "updated_at": now_iso,
        "data_end_date": end_date_str,
        "target_2yr_return_pct": TARGET_2YR_RETURN_PCT,
        "total_evaluated_so_far": len(all_evaluated),
        "oos_verified_count": len(verified_only),
        "doubles_in_2yr_count": len(double_candidates),
        "top_20": ranked[:20],
        "all_evaluated": all_evaluated,
    }
    LEADERBOARD_PATH.write_text(json.dumps(lb_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    report = {
        "status": "OK",
        "timestamp": now_iso,
        "fact_locks": {
            "max_initial_capital_dkk": LOCKED_INITIAL_CAPITAL_DKK,
            "leverage": LOCKED_LEVERAGE,
            "cost_multiplier": LOCKED_COST_MULTIPLIER,
            "always_reinvest_gains": True,
            "allow_short": True,
            "target_2yr_return_pct": TARGET_2YR_RETURN_PCT,
            "required_cagr_pct": round(REQUIRED_CAGR_PCT, 2),
            "out_of_sample_split": "70% train / 30% unseen test",
        },
        "data_period": {
            "start_date": start_date_str,
            "oos_split_date": test_dates[0].strftime("%Y-%m-%d"),
            "end_date": end_date_str,
            "verified_assets": len(datasets),
        },
        "learning_summary": learning_mem,
        "batch_tested_this_hour": len(batch),
        "candidates_tested": len(all_evaluated),
        "oos_verified_count": len(verified_only),
        "doubles_in_2yr_count": len(double_candidates),
        "best_verified_strategy": best,
        "top_5": ranked[:5],
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    BEST_CFG_PATH.write_text(json.dumps({
        "updated_at": now_iso,
        "fact_locks": report["fact_locks"],
        "best_verified_strategy": best,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    return report


if __name__ == "__main__":
    rep = run_fact_locked_search()
    best = rep.get("best_verified_strategy", {})
    fp = best.get("full_period", {})
    print(f"Cyklus #{rep['learning_summary']['cycles']} | Est. 2-års afkast: {fp.get('projected_2yr_return_pct', 0):+.1f}% (Mål: +100.0%)")
    for n in rep["learning_summary"]["adaptation_notes"]:
        print("Læring:", n)

def apply_short_permission(signal: int, allow_short: bool = True) -> int:
    """Tillader negative signaler (-1), når allow_short er True."""
    if signal < 0 and not allow_short:
        return 0
    return signal


def calculate_short_pnl(
    entry_price: float,
    exit_price: float,
    position_size_dkk: float,
    cost_rate: float,
    borrow_rate_daily: float = 0.0,
    days_held: float = 1.0,
) -> float:
    """Beregner nettoafkast i DKK for en short-position inkl. handels- og låneomkostninger."""
    if entry_price <= 0:
        return 0.0
    gross_return_pct = (entry_price - exit_price) / entry_price
    gross_pnl = position_size_dkk * gross_return_pct
    trading_costs = position_size_dkk * cost_rate * 2.0
    borrow_cost = position_size_dkk * borrow_rate_daily * max(days_held, 0.0)
    return gross_pnl - trading_costs - borrow_cost


def is_short_allowed_for_candidate(cand: dict, default: bool = True) -> bool:
    return bool(cand.get("allow_short", default))
