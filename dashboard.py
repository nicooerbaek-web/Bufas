import json
from pathlib import Path
import pandas as pd
import streamlit as st

BASE_DIR = Path(__file__).resolve().parent

st.set_page_config(
    page_title="Trading Bot Dashboard (Bufas)",
    page_icon="\U0001f4c8",
    layout="wide",
)

st.markdown(
    """
    <style>
    .block-container {
        padding-top: 1.4rem;
        padding-bottom: 2.5rem;
        max-width: 1280px;
    }
    [data-testid="stMetric"] {
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.09);
        border-radius: 12px;
        padding: 14px 16px;
    }
    [data-testid="stMetricValue"] {
        font-size: 1.25rem;
        font-weight: 700;
    }
    .lead-box {
        background: linear-gradient(135deg, rgba(59, 130, 246, 0.13), rgba(16, 185, 129, 0.06));
        border: 1px solid rgba(148, 163, 184, 0.2);
        border-radius: 14px;
        padding: 14px 18px;
        margin: 8px 0 16px 0;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _load_json(filename: str, default: dict) -> dict:
    p = BASE_DIR / filename
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return default


best_cfg = _load_json("best_strategy_config.json", {})
lb_data = _load_json("strategy_leaderboard.json", {})
winner_hist = _load_json("winner_history.json", {})
learning_mem = _load_json("learning_memory.json", {})
report = _load_json("optimization_report.json", {})
status_data = _load_json("controller_status.json", {})

st.title("\U0001f4c8 Autonom Trading Bot \u2013 2-\u00c5rs Fordoblingsm\u00e5l (+100%)")
st.caption(
    "10.000 DKK startkapital \u2192 20.000 DKK over 2 \u00e5r (41,42% CAGR) | "
    "Geninvesterer altid gevinst | 1\u00d7 Long & Short tilladt | Fuld omkostningsmodel | 0 DKK drift"
)

best = best_cfg.get("best_verified_strategy") or report.get("best_verified_strategy")

if not best:
    st.info("Ingen vinderstrategi gemt endnu. K\u00f8r botten eller start workflowet under Actions p\u00e5 GitHub.")
else:
    full = best.get("full_period", {})
    oos = best.get("test_30pct_oos", {})
    updated_at = best_cfg.get("updated_at", report.get("timestamp", status_data.get("timestamp", "-")))
    label_txt = best.get("label", best.get("id", "Ukendt"))

    st.markdown(
        f'<div class="lead-box">'
        f'<strong>F\u00f8rende strategi:</strong> {label_txt}'
        f'<br><span style="opacity:0.8;font-size:0.88rem;">Opdateret: {updated_at}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Est. 2-\u00e5rs afkast", f"{float(full.get('projected_2yr_return_pct', 0.0)):+.1f}%", "M\u00e5l: +100.0%")
    c2.metric("CAGR (\u00e5rligt)", f"{float(full.get('cagr_pct', 0.0)):+.1f}%", "Krav: +41.4%/\u00e5r")
    c3.metric("Nettoresultat (periode)", f"{float(full.get('net_pnl', 0.0)):+,.2f} DKK", f"{float(full.get('return_pct', 0.0)):+.2f}%")
    c4.metric("Usete data (sidste 30%)", f"{float(oos.get('net_pnl', 0.0)):+,.2f} DKK", f"{float(oos.get('return_pct', 0.0)):+.2f}%")
    c5.metric("Maks. DD / Gebyrer", f"{float(full.get('max_dd_dkk', 0.0)):,.2f} DKK", f"Gebyr: {float(full.get('costs_dkk', 0.0)):,.2f} DKK")

tab1, tab2, tab3, tab4 = st.tabs([
    "\U0001f3c6 Vinderarkiv & gendannelse",
    "\U0001f4ca Leaderboard",
    "\U0001f9e0 L\u00e6ring & fejl",
    "\U0001f4c4 Paper-trading log",
])

with tab1:
    records = winner_hist.get("records", [])
    if not records:
        st.info("Ingen vinderhistorik registreret i winner_history.json endnu.")
    else:
        rows = []
        for idx, rec in enumerate(records):
            fp = rec.get("full_period", {})
            tp = rec.get("test_30pct_oos", {})
            rows.append({
                "Nr": idx + 1,
                "Tidspunkt": rec.get("recorded_at", ""),
                "Periode": rec.get("data_period", ""),
                "Strategi": rec.get("label", rec.get("strategy_id", "")),
                "Est. 2-\u00e5r %": fp.get("projected_2yr_return_pct", 0.0),
                "CAGR %": fp.get("cagr_pct", 0.0),
                "Netto DKK": fp.get("net_pnl", 0.0),
                "OOS DKK": tp.get("net_pnl", 0.0),
                "Max DD DKK": fp.get("max_dd_dkk", 0.0),
                "Score": rec.get("robust_score", 0.0),
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

        st.markdown("### G\u00e5 tilbage til en tidligere vinderstrategi")
        selected_nr = st.selectbox(
            "V\u00e6lg snapshot fra vinderarkivet",
            options=[r["Nr"] for r in rows],
            index=len(rows) - 1,
            format_func=lambda n: f"#{n} \u2013 {rows[n - 1]['Strategi']} (2-\u00e5r: {rows[n - 1]['Est. 2-\u00e5r %']:+.1f}%)",
        )
        chosen_rec = records[selected_nr - 1]
        if st.button("Aktiv\u00e9r valgt vinder i best_strategy_config.json"):
            restored_strategy = {
                "id": chosen_rec.get("strategy_id"),
                "label": chosen_rec.get("label"),
                **chosen_rec.get("parameters", {}),
                "robust_score": chosen_rec.get("robust_score"),
                "oos_verified": chosen_rec.get("oos_verified"),
                "doubles_in_2yr": chosen_rec.get("doubles_in_2yr", False),
                "full_period": chosen_rec.get("full_period"),
                "test_30pct_oos": chosen_rec.get("test_30pct_oos"),
                "restored_from_snapshot": chosen_rec.get("recorded_at"),
            }
            best_cfg_path = BASE_DIR / "best_strategy_config.json"
            best_cfg_path.write_text(json.dumps({
                "updated_at": chosen_rec.get("recorded_at"),
                "fact_locks": best_cfg.get("fact_locks", report.get("fact_locks", {})),
                "best_verified_strategy": restored_strategy,
            }, indent=2, ensure_ascii=False), encoding="utf-8")
            st.success(f"Gendannede {chosen_rec.get('label')} til best_strategy_config.json.")

with tab2:
    all_eval = lb_data.get("all_evaluated", [])
    if not all_eval:
        st.info("Ingen evaluerede strategier fundet i strategy_leaderboard.json endnu.")
    else:
        only_oos = st.checkbox("Vis kun OOS-godkendte strategier", value=True)
        lb_rows = []
        for item in all_eval:
            if only_oos and not item.get("oos_verified", False):
                continue
            fp = item.get("full_period", {})
            tp = item.get("test_30pct_oos", {})
            lb_rows.append({
                "Strategi": item.get("label", item.get("id", "")),
                "Fordobler 2 \u00e5r": item.get("doubles_in_2yr", False),
                "OOS OK": item.get("oos_verified", False),
                "Est. 2-\u00e5r %": fp.get("projected_2yr_return_pct", 0.0),
                "CAGR %": fp.get("cagr_pct", 0.0),
                "Score": item.get("robust_score", 0.0),
                "Netto DKK": fp.get("net_pnl", 0.0),
                "OOS DKK": tp.get("net_pnl", 0.0),
                "Max DD DKK": fp.get("max_dd_dkk", 0.0),
                "Fejltype": item.get("failure_reason", "NONE"),
            })
        df_lb = pd.DataFrame(lb_rows)
        if not df_lb.empty:
            df_lb = df_lb.sort_values(by="Score", ascending=False)
        st.dataframe(df_lb, use_container_width=True, hide_index=True)

with tab3:
    st.write(f"**Gennemf\u00f8rte l\u00e6ringscyklusser:** `{learning_mem.get('cycles', 0)}`")
    for note in learning_mem.get("adaptation_notes", []):
        st.write(f"- {note}")

    err_counts = learning_mem.get("error_counts", {})
    if err_counts:
        st.markdown("### Registrerede fejlkilder")
        df_err = pd.DataFrame([{"Fejltype": k, "Antal": v} for k, v in err_counts.items()]).sort_values(by="Antal", ascending=False)
        st.dataframe(df_err, use_container_width=True, hide_index=True)

with tab4:
    p_log = _load_json("paper_log.json", {})
    p_state = _load_json("portfolio_state.json", {})
    c_stat = _load_json("controller_status.json", {})

    total_cap = p_log.get("total_capital_dkk", c_stat.get("total_capital_dkk", 10000.0))
    cash_dkk = p_log.get("cash_dkk", p_state.get("cash_dkk", 0.0))
    port_dkk = p_log.get("portfolio_dkk", p_state.get("portfolio_dkk", 0.0))
    open_pos = p_log.get("open_positions") or p_state.get("open_positions") or p_state.get("positions") or []
    if isinstance(open_pos, dict):
        open_pos = [{"Aktiv": k, **v} if isinstance(v, dict) else {"Aktiv": k, "Info": str(v)} for k, v in open_pos.items()]

    raw_logs = []
    for src_list in [p_log.get("cycle_logs", []), p_log.get("logs", []), c_stat.get("logs", [])]:
        if isinstance(src_list, list):
            for item in src_list:
                if item and item not in raw_logs:
                    raw_logs.append(item)

    parsed_paper_rows = []
    for line in raw_logs:
        txt_line = str(line)
        if "[K?BT - PAPER]" in txt_line or "[S?LGT - PAPER]" in txt_line or "PAPER]" in txt_line:
            parts = txt_line.split("|")
            parsed_paper_rows.append({
                "H?ndelse": parts[0].strip() if len(parts) > 0 else txt_line,
                "Stop / Detalje": parts[1].strip() if len(parts) > 1 else "",
            })

    open_cnt = p_log.get("open_positions_count")
    if not open_cnt:
        open_cnt = len(open_pos) if open_pos else len(parsed_paper_rows)

    st.markdown(
        '<div class="lead-box">'
        '<strong>Paper-trading status &amp; h?ndelseslog</strong>'
        '<br><span style="opacity:0.8;font-size:0.88rem;">Live overblik over kapital, paper-positioner, trailing stop-loss og controller-h?ndelser</span>'
        '</div>',
        unsafe_allow_html=True,
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Kontant", f"{float(cash_dkk or 0):,.2f} DKK")
    k2.metric("Portef?lje", f"{float(port_dkk or 0):,.2f} DKK")
    k3.metric("Samlet kapital", f"{float(total_cap or 0):,.2f} DKK")
    k4.metric("Paper-poster", str(open_cnt))

    st.markdown("#### Aktive paper-positioner")
    if open_pos:
        st.dataframe(pd.DataFrame(open_pos), use_container_width=True, hide_index=True)
    elif parsed_paper_rows:
        st.dataframe(pd.DataFrame(parsed_paper_rows), use_container_width=True, hide_index=True)
    else:
        st.info("Ingen ?bne paper-positioner registreret i tabellen i ?jeblikket.")

    col_left, col_right = st.columns([1.2, 1.0])
    with col_left:
        st.markdown("#### Seneste h?ndelser fra controller")
        if raw_logs:
            for line in raw_logs[-10:]:
                st.markdown(f"- {line}")
        else:
            st.caption("Ingen controller-loglinjer endnu.")

    with col_right:
        st.markdown("#### H?ndelseslog (OPEN / SL / CLOSE)")
        ev_list = p_log.get("events") or p_log.get("event_log") or []
        if ev_list:
            st.dataframe(pd.DataFrame(ev_list[::-1]), use_container_width=True, hide_index=True)
        elif parsed_paper_rows:
            st.dataframe(pd.DataFrame(parsed_paper_rows[::-1]), use_container_width=True, hide_index=True)
        else:
            st.caption("Nye OPEN-, SL_UPDATE- og CLOSE-h?ndelser vises her efter n?ste k?rsel.")

    st.markdown("#### Afsluttede paper-handler")
    trades_log = p_log.get("trades") or p_log.get("closed_trades") or p_log.get("history") or []
    if trades_log:
        st.dataframe(pd.DataFrame(trades_log), use_container_width=True, hide_index=True)
    else:
        st.caption("Ingen afsluttede paper-handler logget endnu.")
