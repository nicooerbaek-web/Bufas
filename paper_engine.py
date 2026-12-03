import config
import database
import market_data
import strategy
import risk_manager


def _append_paper_event(event_type: str, **fields) -> None:
    import json
    from datetime import datetime, timezone
    log_path = Path("paper_log.json")
    data = {}
    if log_path.exists():
        try:
            data = json.loads(log_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    events = data.get("events", [])
    if not isinstance(events, list):
        events = []
    entry = {"timestamp": datetime.now(timezone.utc).isoformat(), "event": event_type}
    entry.update(fields)
    events.append(entry)
    data["events"] = events[-500:]
    log_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

def run_trading_cycle() -> list[str]:
    database.init_db()
    logs = []
    if config.LIVE_TRADING_ENABLED:
        return ["SIKKERHEDSSTOP: Live-handel er blokeret."]
    market_snapshots = {}
    for display_name, kraken_code in config.CRYPTO_PAIRS.items():
        df = market_data.fetch_crypto_ohlcv(kraken_code)
        if not df.empty:
            market_snapshots[display_name] = {"engine": "CRYPTO", "currency": "EUR", "df": df, "eval": strategy.evaluate_signal(df)}
        else:
            logs.append(f"[KRYPTO] Kunne ikke hente data for {display_name}")
    for symbol in config.STOCK_SYMBOLS:
        df = market_data.fetch_stock_ohlcv(symbol)
        if not df.empty:
            market_snapshots[symbol] = {"engine": "STOCK", "currency": "USD", "df": df, "eval": strategy.evaluate_signal(df)}
        else:
            logs.append(f"[AKTIER] Kunne ikke hente data for {symbol}")
    for symbol, snap in market_snapshots.items():
        ev = snap["eval"]
        database.log_signal(snap["engine"], symbol, ev["price"], snap["currency"], ev["sma50"], ev["sma200"], ev["rsi"], ev["atr"], ev["signal"], ev["reason"])

    account = database.get_account_state()
    cash_dkk = account["cash_dkk"]
    for _, pos in database.get_open_positions().iterrows():
        symbol = pos["symbol"]
        if symbol not in market_snapshots:
            continue
        ev = market_snapshots[symbol]["eval"]
        price_native = ev["price"]
        price_dkk = price_native * config.FX_RATES_TO_DKK[pos["currency"]]

        if price_native <= pos["stop_loss_native"]:
            exit_reason = "TRAILING_PROFIT" if price_native > pos["entry_price_native"] else "STOP_LOSS"
            exit_cost_dkk = risk_manager.calculate_trade_cost_dkk(pos["engine"], pos["quantity"] * price_dkk)
            res = database.close_position_and_log_trade(int(pos["id"]), price_native, price_dkk, exit_cost_dkk, exit_reason)
            if res:
                cash_dkk += (res["gross_exit_dkk"] - res["exit_cost_dkk"])
                logs.append(f"[LUKKET - {exit_reason}] {symbol}: P/L = {res['pnl_dkk']:.2f} DKK")
                _append_paper_event("CLOSE", symbol=symbol, reason=exit_reason, price_native=price_native, pnl_dkk=round(float(res["pnl_dkk"]), 2))
        elif ev["atr"] and ev["atr"] > 0:
            new_sl = price_native - (config.ATR_STOP_MULTIPLIER * float(ev["atr"]))
            if new_sl > pos["stop_loss_native"]:
                database.update_position_stop_loss(int(pos["id"]), new_sl)
                logs.append(f"[TRAILING STOP HÆVET] {symbol}: Ny SL = {new_sl:.2f} {pos['currency']}")

    open_positions = database.get_open_positions()
    portfolio_value_dkk = sum(pos["quantity"] * (market_snapshots[pos["symbol"]]["eval"]["price"] * config.FX_RATES_TO_DKK[pos["currency"]] if pos["symbol"] in market_snapshots else pos["entry_price_dkk"]) for _, pos in open_positions.iterrows())
    total_equity_dkk = cash_dkk + portfolio_value_dkk
    try:
        import json as _json
        _log_path = Path("paper_log.json")
        _p_log = _json.loads(_log_path.read_text(encoding="utf-8-sig")) if _log_path.exists() else {}
        if not isinstance(_p_log, dict):
            _p_log = {}
        _open_rows = open_positions.to_dict(orient="records") if hasattr(open_positions, "to_dict") else []
        _closed_rows = []
        for _fn in ["get_closed_trades", "get_trades", "get_trade_history"]:
            if hasattr(database, _fn):
                _res = getattr(database, _fn)()
                if hasattr(_res, "to_dict"):
                    _closed_rows = _res.to_dict(orient="records")
                elif isinstance(_res, list):
                    _closed_rows = _res
                break
        _existing_logs = _p_log.get("cycle_logs") or []
        if not isinstance(_existing_logs, list):
            _existing_logs = []
        for _l in logs:
            if _l not in _existing_logs:
                _existing_logs.append(_l)
        _p_log["cash_dkk"] = round(float(cash_dkk), 2)
        _p_log["portfolio_dkk"] = round(float(portfolio_value_dkk), 2)
        _p_log["total_capital_dkk"] = round(float(total_equity_dkk), 2)
        _p_log["open_positions_count"] = len(_open_rows)
        _p_log["open_positions"] = _open_rows
        if _closed_rows:
            _p_log["trades"] = _closed_rows
        _p_log["cycle_logs"] = _existing_logs
        _log_path.write_text(_json.dumps(_p_log, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    except Exception as _exc:
        logs.append(f"[LOG-SYNC ADVARSEL] {_exc}")
    peak_equity_dkk = max(account["peak_equity_dkk"], total_equity_dkk)
    database.update_account_state(cash_dkk, peak_equity_dkk)

    open_symbols = set(open_positions["symbol"].tolist())
    for symbol, snap in market_snapshots.items():
        if symbol in open_symbols or snap["eval"]["signal"] != "BUY":
            continue
        risk_status = risk_manager.get_risk_status(total_equity_dkk)
        if not risk_status["can_open_new_trade"]:
            logs.append(f"[RISIKO-STOP] Kan ikke købe {symbol}: {', '.join(risk_status['reasons'])}")
            break
        ev = snap["eval"]
        qty, msg = risk_manager.calculate_position_size(snap["engine"], ev["price"], ev["stop_loss"], snap["currency"], cash_dkk)
        if qty <= 0:
            logs.append(f"[AFVIST] {symbol}: {msg}")
            continue
        entry_price_dkk = ev["price"] * config.FX_RATES_TO_DKK[snap["currency"]]
        trade_value_dkk = qty * entry_price_dkk
        entry_cost_dkk = risk_manager.calculate_trade_cost_dkk(snap["engine"], trade_value_dkk)
        if (trade_value_dkk + entry_cost_dkk) > cash_dkk:
            logs.append(f"[AFVIST] {symbol}: Ikke nok kontanter efter omkostninger.")
            continue
        database.add_position(snap["engine"], symbol, snap["currency"], qty, ev["price"], entry_price_dkk, ev["stop_loss"], 0.0, entry_cost_dkk)
        cash_dkk -= (trade_value_dkk + entry_cost_dkk)
        database.update_account_state(cash_dkk, peak_equity_dkk)
        open_symbols.add(symbol)
        logs.append(f"[KØBT - PAPER] {symbol} ({snap['engine']}): {qty} stk @ {ev['price']:.2f} {snap['currency']} | Trailing SL: {ev['stop_loss']:.2f}")
    return logs or ["Scanning gennemført. Ingen nye handler eller lukninger."]

if __name__ == "__main__":
    for line in run_trading_cycle():
        print(line)
