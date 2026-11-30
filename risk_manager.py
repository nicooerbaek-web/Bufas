import math
import config
import database

def calculate_trade_cost_dkk(engine: str, trade_value_dkk: float) -> float:
    c = config.COSTS[engine]
    pct_cost = trade_value_dkk * (c["fee_pct"] + c["slippage_pct"] + c["fx_fee_pct"])
    return max(pct_cost, c["min_fee_dkk"])

def get_risk_status(current_equity_dkk: float) -> dict:
    account = database.get_account_state()
    open_positions = database.get_open_positions()
    today_pnl = database.get_today_realized_pnl()
    peak_equity = max(account["peak_equity_dkk"], current_equity_dkk)
    drawdown_dkk = max(0.0, peak_equity - current_equity_dkk)
    daily_loss_dkk = abs(min(0.0, today_pnl))
    reasons = []
    if len(open_positions) >= config.MAX_OPEN_POSITIONS:
        reasons.append(f"Maks. antal åbne positioner nået ({len(open_positions)}/{config.MAX_OPEN_POSITIONS})")
    if daily_loss_dkk >= config.DAILY_LOSS_LIMIT_DKK:
        reasons.append(f"Daglig tabsgrænse nået ({daily_loss_dkk:.2f} / {config.DAILY_LOSS_LIMIT_DKK:.2f} DKK)")
    if drawdown_dkk >= config.MAX_DRAWDOWN_LIMIT_DKK:
        reasons.append(f"Samlet drawdown-grænse nået ({drawdown_dkk:.2f} / {config.MAX_DRAWDOWN_LIMIT_DKK:.2f} DKK)")
    return {"can_open_new_trade": len(reasons) == 0, "reasons": reasons, "open_positions_count": len(open_positions), "daily_loss_dkk": daily_loss_dkk, "drawdown_dkk": drawdown_dkk, "peak_equity_dkk": peak_equity}

def calculate_position_size(engine: str, entry_price_native: float, stop_loss_native: float, currency: str, available_cash_dkk: float) -> tuple[float, str]:
    if entry_price_native <= 0 or stop_loss_native <= 0:
        return 0.0, "Ugyldig kurs eller stop-loss"
    risk_per_unit_native = entry_price_native - stop_loss_native
    if risk_per_unit_native <= 0:
        return 0.0, "Stop-loss skal ligge under indgangskurs"
    fx_rate = config.FX_RATES_TO_DKK[currency]
    entry_price_dkk = entry_price_native * fx_rate
    risk_per_unit_dkk = risk_per_unit_native * fx_rate
    qty_by_risk = (config.MAX_RISK_PER_TRADE_DKK * 0.95) / risk_per_unit_dkk
    qty_by_cash = (available_cash_dkk * 0.98) / entry_price_dkk
    qty = min(qty_by_risk, qty_by_cash)
    if engine == "STOCK" and not config.ALLOW_FRACTIONAL_SHARES:
        qty = float(math.floor(qty))
    elif engine == "STOCK":
        qty = round(qty, 4)
    else:
        qty = round(qty, 6)
    if qty <= 0:
        return 0.0, "Utilstrækkelig kapital eller for bred stop-loss"
    if (qty * risk_per_unit_dkk) > config.MAX_RISK_PER_TRADE_DKK:
        return 0.0, "Beregnet risiko overstiger 200 DKK loftet"
    return qty, "OK"
