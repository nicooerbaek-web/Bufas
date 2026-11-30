import streamlit as st
import pandas as pd
import plotly.express as px
import config, database, risk_manager, paper_engine, market_data, backtest, universe_scanner

st.set_page_config(page_title="Dual Trading Bot v1.9 – Nye Strategikoncepter", layout="wide")
database.init_db()
st.title("Dual Trading Bot v1.9 – RSI(2) Swing, Momentum Rotation & Squeeze")

if not config.LIVE_TRADING_ENABLED:
    st.info("Sikkerhedsstatus: **PAPER TRADING AKTIV** – Live-handel er deaktiveret.")

with st.sidebar:
    st.header("Kontrolpanel")
    if st.button("Kør markedsscanning & paper-handel nu", type="primary", use_container_width=True):
        with st.spinner("Scanner univers og udvælger Top-10..."):
            _, top_df = universe_scanner.select_top_10_per_engine(top_n=10)
            st.session_state["top_10_df"] = top_df
            st.session_state["last_logs"] = paper_engine.run_trading_cycle()
        st.rerun()
    if st.button("Vis Top-10 kandidater nu", use_container_width=True):
        with st.spinner("Rangerer aktier og krypto efter trend & momentum..."):
            _, top_df = universe_scanner.select_top_10_per_engine(top_n=10)
            st.session_state["top_10_df"] = top_df
        st.rerun()
    if st.button("Tjek Kraken handelspar", use_container_width=True):
        with st.spinner("Kontrollerer Kraken API..."):
            st.session_state["kraken_status"] = market_data.check_kraken_pairs_availability()
    st.divider()
    st.subheader("Aktive risikogrænser")
    st.write(f"- Startkapital: **{config.INITIAL_CAPITAL_DKK:,.0f} DKK**")
    st.write(f"- Maks. risiko/handel: **{config.MAX_RISK_PER_TRADE_DKK:,.0f} DKK**")
    st.write(f"- Maks. åbne positioner: **{config.MAX_OPEN_POSITIONS}**")
    st.write(f"- Daglig tabsgrænse: **{config.DAILY_LOSS_LIMIT_DKK:,.0f} DKK**")
    st.write(f"- Drawdown-grænse: **{config.MAX_DRAWDOWN_LIMIT_DKK:,.0f} DKK**")

if "kraken_status" in st.session_state:
    st.sidebar.write("**Kraken tilgængelighed:**")
    for pair, ok in st.session_state["kraken_status"].items():
        st.sidebar.write(f"{'✅' if ok else '❌'} {pair}")

account = database.get_account_state()
positions_df = database.get_open_positions()
trades_df = database.get_trades()
signals_df = database.get_latest_signals()

cash_dkk = account["cash_dkk"]
portfolio_value_dkk = (positions_df["quantity"] * positions_df["entry_price_dkk"]).sum() if not positions_df.empty else 0.0
total_capital_dkk = cash_dkk + portfolio_value_dkk
total_pnl_dkk = total_capital_dkk - config.INITIAL_CAPITAL_DKK
total_return_pct = (total_pnl_dkk / config.INITIAL_CAPITAL_DKK) * 100.0
total_costs_dkk = trades_df["total_costs_dkk"].sum() if not trades_df.empty else 0.0
risk_status = risk_manager.get_risk_status(total_capital_dkk)

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Samlet kapital", f"{total_capital_dkk:,.2f} DKK")
c2.metric("Kontantbeholdning", f"{cash_dkk:,.2f} DKK")
c3.metric("Porteføljeværdi", f"{portfolio_value_dkk:,.2f} DKK")
c4.metric("Samlet gevinst/tab", f"{total_pnl_dkk:,.2f} DKK", f"{total_return_pct:.2f}%")
c5.metric("Handelsomkostninger", f"{total_costs_dkk:,.2f} DKK")

st.subheader("Risikostatus (Begge motorer)")
r1, r2, r3, r4 = st.columns(4)
r1.metric("Åbne positioner", f"{risk_status['open_positions_count']} / {config.MAX_OPEN_POSITIONS}")
r2.metric("Dagligt tab", f"{risk_status['daily_loss_dkk']:.2f} / {config.DAILY_LOSS_LIMIT_DKK:.0f} DKK")
r3.metric("Aktuel drawdown", f"{risk_status['drawdown_dkk']:.2f} / {config.MAX_DRAWDOWN_LIMIT_DKK:.0f} DKK")
r4.metric("Nye handler tilladt", "JA" if risk_status["can_open_new_trade"] else "NEJ")

if not risk_status["can_open_new_trade"]:
    st.error("Handel blokeret af risikostyring: " + " | ".join(risk_status["reasons"]))
if "last_logs" in st.session_state:
    with st.expander("Seneste scanningslog", expanded=True):
        for entry in st.session_state["last_logs"]:
            st.write(f"- {entry}")

if "top_10_df" in st.session_state and not st.session_state["top_10_df"].empty:
    st.subheader("Aktuel Top-10 rangering (Trend & Momentum)")
    st.dataframe(st.session_state["top_10_df"], use_container_width=True)

st.divider()
tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "Aktive positioner", "Købs- & salgssignaler", "Handelsjournal", "Daglig & månedlig rapport", "Historisk Backtest"
])

with tab1:
    if positions_df.empty:
        st.write("Ingen aktive positioner i øjeblikket.")
    else:
        st.dataframe(positions_df[["engine", "symbol", "quantity", "entry_price_native", "currency", "stop_loss_native", "entry_cost_dkk", "opened_at"]], use_container_width=True)

with tab2:
    if signals_df.empty:
        st.write("Ingen signaler endnu. Tryk på 'Kør markedsscanning & paper-handel nu'.")
    else:
        st.dataframe(signals_df[["engine", "symbol", "signal", "price_native", "currency", "sma50", "sma200", "rsi", "atr", "reason", "scanned_at"]], use_container_width=True)

with tab3:
    if trades_df.empty:
        st.write("Ingen afsluttede handler endnu.")
    else:
        st.dataframe(trades_df[["engine", "symbol", "quantity", "entry_price_native", "exit_price_native", "total_costs_dkk", "pnl_dkk", "pnl_pct", "exit_reason", "closed_at"]], use_container_width=True)

with tab4:
    if trades_df.empty:
        st.write("Ingen afsluttede handler til rapportering endnu.")
    else:
        report_df = trades_df.copy()
        report_df["closed_dt"] = pd.to_datetime(report_df["closed_at"])
        report_df["Dag"] = report_df["closed_dt"].dt.strftime("%Y-%m-%d")
        report_df["Måned"] = report_df["closed_dt"].dt.strftime("%Y-%m")
        col_d, col_m = st.columns(2)
        with col_d:
            st.write("**Daglig rapport (DKK)**")
            st.dataframe(report_df.groupby("Dag")[["pnl_dkk", "total_costs_dkk"]].sum().reset_index(), use_container_width=True)
        with col_m:
            st.write("**Månedlig rapport (DKK)**")
            st.dataframe(report_df.groupby("Måned")[["pnl_dkk", "total_costs_dkk"]].sum().reset_index(), use_container_width=True)

with tab5:
    st.subheader("Historisk Backtest (~2 år) – Helt nye strategikoncepter")
    col_m1, col_m2, col_m3 = st.columns(3)
    with col_m1:
        mode = st.selectbox("Handelsmotor", ["ALLE", "AKTIER", "KRYPTO"])
    with col_m2:
        selection_mode = st.selectbox("Univers", ["FAST_LISTE", "DYNAMISK_TOP10"])
    with col_m3:
        variant = st.selectbox("Strategikoncept", ["MOMENTUM_ROT_2X", "MOMENTUM_ROT_1X", "RSI2_SWING_2X", "RSI2_SWING_1X", "SQUEEZE_2X"])

    col_b1, col_b2 = st.columns(2)
    with col_b1:
        if st.button("Test alle 6 nye strategikoncepter", type="primary", use_container_width=True):
            with st.spinner("Kører RSI(2) Swing, Momentum Rotation og Squeeze Breakout..."):
                st.session_state["scenario_df"] = backtest.run_scenario_matrix(mode, selection_mode)
    with col_b2:
        if st.button("Kør detaljeret backtest på valgt koncept", use_container_width=True):
            with st.spinner("Simulerer valgt strategikoncept..."):
                st.session_state["bt_result"] = backtest.run_backtest(mode, selection_mode, variant)

    if "scenario_df" in st.session_state and not st.session_state["scenario_df"].empty:
        st.write("**Resultat: Sammenligning af nye strategikoncepter (Start: 10.000 DKK)**")
        st.dataframe(st.session_state["scenario_df"], use_container_width=True)

    if "bt_result" in st.session_state:
        res = st.session_state["bt_result"]
        if "error" in res:
            st.error(res["error"])
        else:
            s = res["summary"]
            st.caption(f"Profit Factor: **{s['profit_factor']:.2f}**")
            b1, b2, b3, b4, b5 = st.columns(5)
            b1.metric("Slutkapital", f"{s['final_equity']:,.2f} DKK", f"{s['return_pct']:.2f}%")
            b2.metric("Antal handler", s["total_trades"])
            b3.metric("Win-rate", f"{s['win_rate']:.1f}%")
            b4.metric("Maks. Drawdown", f"{s['max_drawdown_dkk']:,.2f} DKK")
            b5.metric("Samlede omkostninger", f"{s['total_costs_dkk']:,.2f} DKK")

            if not res["equity_df"].empty:
                fig = px.line(res["equity_df"], x="Dato", y="Kapital (DKK)", title="Kapitalkurve (Backtest)")
                st.plotly_chart(fig, use_container_width=True)

            if not res["trades_df"].empty:
                st.write("**Simulerede handler**")
                st.dataframe(res["trades_df"], use_container_width=True)
            else:
                st.info("Ingen handler udløst i perioden med de nuværende regler.")
