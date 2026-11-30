import sqlite3
from datetime import datetime, date
import pandas as pd
import config

def get_connection():
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS account_state (id INTEGER PRIMARY KEY CHECK (id = 1), cash_dkk REAL NOT NULL, peak_equity_dkk REAL NOT NULL, updated_at TEXT NOT NULL)")
    cur.execute("CREATE TABLE IF NOT EXISTS positions (id INTEGER PRIMARY KEY AUTOINCREMENT, engine TEXT NOT NULL, symbol TEXT NOT NULL UNIQUE, currency TEXT NOT NULL, quantity REAL NOT NULL, entry_price_native REAL NOT NULL, entry_price_dkk REAL NOT NULL, stop_loss_native REAL NOT NULL, take_profit_native REAL NOT NULL, entry_cost_dkk REAL NOT NULL, opened_at TEXT NOT NULL)")
    cur.execute("CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY AUTOINCREMENT, engine TEXT NOT NULL, symbol TEXT NOT NULL, currency TEXT NOT NULL, quantity REAL NOT NULL, entry_price_native REAL NOT NULL, exit_price_native REAL NOT NULL, entry_price_dkk REAL NOT NULL, exit_price_dkk REAL NOT NULL, total_costs_dkk REAL NOT NULL, pnl_dkk REAL NOT NULL, pnl_pct REAL NOT NULL, exit_reason TEXT NOT NULL, opened_at TEXT NOT NULL, closed_at TEXT NOT NULL)")
    cur.execute("CREATE TABLE IF NOT EXISTS signals (id INTEGER PRIMARY KEY AUTOINCREMENT, scanned_at TEXT NOT NULL, engine TEXT NOT NULL, symbol TEXT NOT NULL, price_native REAL NOT NULL, currency TEXT NOT NULL, sma50 REAL, sma200 REAL, rsi REAL, atr REAL, signal TEXT NOT NULL, reason TEXT NOT NULL)")
    cur.execute("SELECT COUNT(*) FROM account_state")
    if cur.fetchone()[0] == 0:
        now = datetime.now().isoformat(timespec="seconds")
        cur.execute("INSERT INTO account_state (id, cash_dkk, peak_equity_dkk, updated_at) VALUES (1, ?, ?, ?)", (config.INITIAL_CAPITAL_DKK, config.INITIAL_CAPITAL_DKK, now))
    conn.commit()
    conn.close()

def get_account_state():
    conn = get_connection()
    row = conn.execute("SELECT * FROM account_state WHERE id = 1").fetchone()
    conn.close()
    return dict(row)

def update_account_state(cash_dkk: float, peak_equity_dkk: float):
    conn = get_connection()
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute("UPDATE account_state SET cash_dkk = ?, peak_equity_dkk = ?, updated_at = ? WHERE id = 1", (cash_dkk, peak_equity_dkk, now))
    conn.commit()
    conn.close()

def get_open_positions() -> pd.DataFrame:
    conn = get_connection()
    df = pd.read_sql_query("SELECT * FROM positions ORDER BY opened_at DESC", conn)
    conn.close()
    return df

def add_position(engine, symbol, currency, quantity, entry_price_native, entry_price_dkk, stop_loss_native, take_profit_native, entry_cost_dkk):
    conn = get_connection()
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute("INSERT INTO positions (engine, symbol, currency, quantity, entry_price_native, entry_price_dkk, stop_loss_native, take_profit_native, entry_cost_dkk, opened_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (engine, symbol, currency, quantity, entry_price_native, entry_price_dkk, stop_loss_native, take_profit_native, entry_cost_dkk, now))
    conn.commit()
    conn.close()

def close_position_and_log_trade(position_id, exit_price_native, exit_price_dkk, exit_cost_dkk, exit_reason):
    conn = get_connection()
    pos = conn.execute("SELECT * FROM positions WHERE id = ?", (position_id,)).fetchone()
    if not pos:
        conn.close()
        return None
    pos = dict(pos)
    gross_entry_dkk = pos["quantity"] * pos["entry_price_dkk"]
    gross_exit_dkk = pos["quantity"] * exit_price_dkk
    total_costs_dkk = pos["entry_cost_dkk"] + exit_cost_dkk
    pnl_dkk = (gross_exit_dkk - gross_entry_dkk) - total_costs_dkk
    pnl_pct = (pnl_dkk / gross_entry_dkk) * 100.0 if gross_entry_dkk > 0 else 0.0
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute("INSERT INTO trades (engine, symbol, currency, quantity, entry_price_native, exit_price_native, entry_price_dkk, exit_price_dkk, total_costs_dkk, pnl_dkk, pnl_pct, exit_reason, opened_at, closed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (pos["engine"], pos["symbol"], pos["currency"], pos["quantity"], pos["entry_price_native"], exit_price_native, pos["entry_price_dkk"], exit_price_dkk, total_costs_dkk, pnl_dkk, pnl_pct, exit_reason, pos["opened_at"], now))
    conn.execute("DELETE FROM positions WHERE id = ?", (position_id,))
    conn.commit()
    conn.close()
    return {"gross_exit_dkk": gross_exit_dkk, "exit_cost_dkk": exit_cost_dkk, "pnl_dkk": pnl_dkk}

def log_signal(engine, symbol, price_native, currency, sma50, sma200, rsi, atr, signal, reason):
    conn = get_connection()
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute("INSERT INTO signals (scanned_at, engine, symbol, price_native, currency, sma50, sma200, rsi, atr, signal, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (now, engine, symbol, price_native, currency, sma50, sma200, rsi, atr, signal, reason))
    conn.commit()
    conn.close()

def get_trades() -> pd.DataFrame:
    conn = get_connection()
    df = pd.read_sql_query("SELECT * FROM trades ORDER BY closed_at DESC", conn)
    conn.close()
    return df

def get_latest_signals() -> pd.DataFrame:
    conn = get_connection()
    df = pd.read_sql_query("SELECT s.* FROM signals s INNER JOIN (SELECT symbol, MAX(id) AS max_id FROM signals GROUP BY symbol) latest ON s.id = latest.max_id ORDER BY s.engine, s.symbol", conn)
    conn.close()
    return df

def get_today_realized_pnl() -> float:
    conn = get_connection()
    today_str = date.today().isoformat()
    row = conn.execute("SELECT COALESCE(SUM(pnl_dkk), 0.0) FROM trades WHERE closed_at LIKE ?", (f"{today_str}%",)).fetchone()
    conn.close()
    return float(row[0])

def update_position_stop_loss(position_id: int, new_stop_loss: float):
    conn = get_connection()
    conn.execute("UPDATE positions SET stop_loss_native = ? WHERE id = ?", (new_stop_loss, position_id))
    conn.commit()
    conn.close()
