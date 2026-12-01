import json
from datetime import datetime, timezone
import config
import database
import risk_manager
import paper_engine
import auto_optimize

def run_autonomous_controller() -> dict:
    database.init_db()
    account = database.get_account_state()
    positions_df = database.get_open_positions()
    trades_df = database.get_trades()

    cash_dkk = float(account["cash_dkk"])
    portfolio_dkk = float((positions_df["quantity"] * positions_df["entry_price_dkk"]).sum()) if not positions_df.empty else 0.0
    total_capital_dkk = cash_dkk + portfolio_dkk
    risk_status = risk_manager.get_risk_status(total_capital_dkk)

    opt_report = auto_optimize.run_fact_locked_search(mode="ALLE", selection_mode="FAST_LISTE")

    logs = []
    if opt_report.get("status") != "OK":
        logs.append(f"STOP: Realitetskontrol afviste datagrundlaget ({opt_report.get('reason')}).")
    else:
        best = opt_report["best_verified_strategy"]
        fp = best["full_period"]
        oos = best["test_30pct_oos"]
        logs.append(
            f"Fakta-låst søgning færdig ({opt_report['candidates_tested']} testet, {opt_report['oos_verified_count']} godkendt på usete data frem til {opt_report['data_period']['end_date']}): "
            f"Vinder = {best['label']} | Hele perioden: {fp['net_pnl']:+.2f} DKK ({fp['return_pct']:+.2f}%), "
            f"omkostninger: {fp['costs_dkk']:.2f} DKK | Usete sidste 30%: {oos['net_pnl']:+.2f} DKK."
        )
        if risk_status["can_open_new_trade"]:
            logs.extend(paper_engine.run_trading_cycle())
        else:
            logs.append("Risikokontrol blokerede nye handler: " + " | ".join(risk_status["reasons"]))

    summary = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "fact_locks": opt_report.get("fact_locks", {}),
        "live_trading_enabled": bool(config.LIVE_TRADING_ENABLED),
        "total_capital_dkk": round(total_capital_dkk, 2),
        "risk_can_trade": bool(risk_status["can_open_new_trade"]),
        "best_verified_strategy": opt_report.get("best_verified_strategy", {}).get("label"),
        "logs": logs,
    }

    with open("controller_status.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    open_records = positions_df.to_dict(orient="records") if not positions_df.empty else []
    closed_records = trades_df.tail(200).to_dict(orient="records") if not trades_df.empty else []
    paper_payload = {
        "updated_at": summary["timestamp"],
        "live_trading_enabled": bool(config.LIVE_TRADING_ENABLED),
        "cash_dkk": round(cash_dkk, 2),
        "portfolio_dkk": round(portfolio_dkk, 2),
        "total_capital_dkk": round(total_capital_dkk, 2),
        "best_verified_strategy": summary["best_verified_strategy"],
        "open_positions_count": len(open_records),
        "open_positions": open_records,
        "trades": closed_records,
        "cycle_logs": logs,
    }
    with open("paper_log.json", "w", encoding="utf-8") as f:
        json.dump(paper_payload, f, indent=2, ensure_ascii=False)

    return summary

if __name__ == "__main__":
    res = run_autonomous_controller()
    for line in res["logs"]:
        print(line)
