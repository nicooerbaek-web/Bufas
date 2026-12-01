
<style>
.block-container {
    padding-top: 1.4rem;
    padding-bottom: 2.5rem;
    max-width: 1280px;
}
[data-testid="stMetric"] {
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px;
    padding: 14px 16px;
}
[data-testid="stMetricLabel"] {
    font-size: 0.78rem;
    letter-spacing: 0.02em;
    opacity: 0.8;
}
[data-testid="stMetricValue"] {
    font-size: 1.55rem;
    font-weight: 700;
}
.hero-banner {
    background: linear-gradient(135deg, rgba(59, 130, 246, 0.12), rgba(16, 185, 129, 0.06));
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 14px;
    padding: 16px 20px;
    margin: 10px 0 18px 0;
}
.hero-title {
    font-size: 1.05rem;
    font-weight: 700;
    margin-bottom: 4px;
}
.hero-sub {
    font-size: 0.86rem;
    opacity: 0.85;
}
div[data-testid="stTabs"] button {
    font-weight: 600;
    border-radius: 8px 8px 0 0;
}
</style>

﻿import json
from pathlib import Path
import pandas as pd
import streamlit as st

BASE_DIR = Path(__file__).resolve().parent

st.set_page_config(
    page_title="Trading Bot Dashboard (Bufas)",
    page_icon="📈",
    layout="wide",
)


def _load_json(filename: str, default: dict) -> dict:
    p = BASE_DIR / filename
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


best_cfg = _load_json("best_strategy_config.json", {})
lb_data = _load_json("strategy_leaderboard.json", {})
winner_hist = _load_json("winner_history.json", {})
learning_mem = _load_json("learning_memory.json", {})
report = _load_json("optimization_report.json", {})

st.title("📈 Autonom Trading Bot – 2-Års Fordoblingsmål (+100%)")
st.caption("10.000 DKK startkapital → 20.000 DKK over 2 år (41,42% CAGR) | Geninvesterer altid gevinst | 1× Long & Short tilladt | Fuld omkostningsmodel | 0 DKK drift")

best = best_cfg.get("best_verified_strategy") or report.get("best_verified_strategy")

if not best:
    st.info("Ingen vinderstrategi gemt endnu. Kør botten eller start workflowet under Actions på GitHub.")
else:
    full = best.get("full_period", {})
    oos = best.get("test_30pct_oos", {})

    st.subheader("Aktuel førende strategi")
    st.write(f"**{best.get('label', best.get('id', 'Ukendt'))}** — Opdateret: `{best_cfg.get('updated_at', report.get('timestamp', '-'))}`")

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Est. 2-års afkast", f"{full.get('projected_2yr_return_pct', 0.0):+.1f}%", "Mål: +100.0%")
    c2.metric("CAGR (årligt)", f"{full.get('cagr_pct', 0.0):+.1f}%", "Krav: +41.4%/år")
    c3.metric("Nettoresultat (periode)", f"{full.get('net_pnl', 0.0):+,.2f} DKK", f"{full.get('return_pct', 0.0):+.2f}%")
    c4.metric("Usete data (sidste 30%)", f"{oos.get('net_pnl', 0.0):+,.2f} DKK", f"{oos.get('return_pct', 0.0):+.2f}%")
    c5.metric("Maks. DD / Gebyrer", f"{full.get('max_dd_dkk', 0.0):,.2f} DKK", f"Gebyr: {full.get('costs_dkk', 0.0):,.2f} DKK")

tab1, tab2, tab3, tab4 = st.tabs(["🏆 Vinderarkiv & gendannelse", "📊 Leaderboard", "🧠 Læring & fejl", "📄 Paper-trading log"])

with tab1:
    records = winner_hist.get("records", [])
    if not records:
        st.write("Ingen vinderhistorik registreret i `winner_history.json` endnu.")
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
                "Est. 2-år %": fp.get("projected_2yr_return_pct", 0.0),
                "CAGR %": fp.get("cagr_pct", 0.0),
                "Netto DKK": fp.get("net_pnl", 0.0),
                "OOS DKK": tp.get("net_pnl", 0.0),
                "Max DD DKK": fp.get("max_dd_dkk", 0.0),
                "Score": rec.get("robust_score", 0.0),
            })
        df_win = pd.DataFrame(rows)
        st.dataframe(df_win, use_container_width=True, hide_index=True)

        st.markdown("### Gå tilbage til en tidligere vinderstrategi")
        selected_nr = st.selectbox(
            "Vælg snapshot fra vinderarkivet",
            options=[r["Nr"] for r in rows],
            index=len(rows) - 1,
            format_func=lambda n: f"#{n} – {rows[n - 1]['Strategi']} (2-år: {rows[n - 1]['Est. 2-år %']:+.1f}%)",
        )
        chosen_rec = records[selected_nr - 1]
        if st.button("Aktivér valgt vinder i best_strategy_config.json"):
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
            BEST_CFG_PATH = BASE_DIR / "best_strategy_config.json"
            BEST_CFG_PATH.write_text(json.dumps({
                "updated_at": chosen_rec.get("recorded_at"),
                "fact_locks": best_cfg.get("fact_locks", report.get("fact_locks", {})),
                "best_verified_strategy": restored_strategy,
            }, indent=2, ensure_ascii=False), encoding="utf-8")
            st.success(f"Gendannede {chosen_rec.get('label')} til best_strategy_config.json.")

with tab2:
    all_eval = lb_data.get("all_evaluated", [])
    if not all_eval:
        st.write("Ingen evaluerede strategier fundet i `strategy_leaderboard.json` endnu.")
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
                "Fordobler 2 år": item.get("doubles_in_2yr", False),
                "OOS OK": item.get("oos_verified", False),
                "Est. 2-år %": fp.get("projected_2yr_return_pct", 0.0),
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
    st.write(f"**Gennemførte læringscyklusser:** `{learning_mem.get('cycles', 0)}`")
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

    st.markdown(
        '<div class="hero-banner">'
        '<div class="hero-title">Paper-trading status &amp; h?ndelseslog</div>'
        '<div class="hero-sub">Live overblik over kapital, ?bne positioner, trailing stop-loss og controller-h?ndelser</div>'
        '</div>',
        unsafe_allow_html=True,
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Kontant", f"{float(p_log.get('cash_dkk', 0.0)):,.2f} DKK")
    c2.metric("Portef?lje", f"{float(p_log.get('portfolio_dkk', 0.0)):,.2f} DKK")
    c3.metric("Samlet kapital", f"{float(p_log.get('total_capital_dkk', 0.0)):,.2f} DKK")
    c4.metric("?bne positioner", str(p_log.get("open_positions_count", 0)))

    st.markdown("#### Aktive paper-positioner")
    open_pos = p_log.get("open_positions") or p_state.get("positions") or []
    if isinstance(open_pos, dict):
        open_pos = [{"Aktiv": k, **v} if isinstance(v, dict) else {"Aktiv": k, "Info": str(v)} for k, v in open_pos.items()]
    if open_pos:
        st.dataframe(pd.DataFrame(open_pos), use_container_width=True, hide_index=True)
    else:
        st.info("Ingen ?bne paper-positioner registreret i tabellen i ?jeblikket.")

    col_left, col_right = st.columns([1.15, 1.0])
    with col_left:
        st.markdown("#### Seneste h?ndelser fra controller")
        cycle_logs = p_log.get("cycle_logs", [])
        if cycle_logs:
            for line in cycle_logs[-8:]:
                st.markdown(f"- {line}")
        else:
            st.caption("Ingen controller-loglinjer endnu.")

    with col_right:
        st.markdown("#### H?ndelseslog (OPEN / SL / CLOSE)")
        ev_list = p_log.get("events", [])
        if ev_list:
            st.dataframe(pd.DataFrame(ev_list[::-1]), use_container_width=True, hide_index=True)
        else:
            st.caption("Nye OPEN-, SL_UPDATE- og CLOSE-h?ndelser vises her efter n?ste k?rsel.")

    st.markdown("#### Afsluttede paper-handler")
    trades_log = p_log.get("trades") or p_log.get("history") or []
    if trades_log:
        st.dataframe(pd.DataFrame(trades_log), use_container_width=True, hide_index=True)
    else:
        st.caption("Ingen afsluttede paper-handler logget endnu.")
