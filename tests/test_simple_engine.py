import json
import threading
import time as _t

import numpy as np
import pandas as pd

from simple_engine import (
    BOT_A_ID,
    BOT_B_ID,
    SIZING_MARGIN_PCT,
    SIZING_MARGIN_USD,
    ScanSettings,
    SimpleStore,
    SimpleTradingEngine,
    adx_wilder,
    bollinger_bands,
    calculate_position_sizing,
    evaluate_pair_guardrails,
    evaluate_reversal,
    evaluate_reversal_with_adx,
    rsi_wilder,
    trade_financials,
)


def make_frame(closes, start_ms, step_ms):
    rows = []
    for i, close in enumerate(closes):
        open_price = close + (0.1 if i % 2 == 0 else -0.1)
        high = max(open_price, close) + 0.4
        low = min(open_price, close) - 0.4
        rows.append({
            "open_time": start_ms + i * step_ms,
            "close_time": start_ms + (i + 1) * step_ms - 1,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": 100.0,
        })
    return pd.DataFrame(rows)


def build_ranging_long_frames():
    """Ranging/oscillating M15 (low ADX < 30) touching Lower BB + bullish M5 reversal."""
    m15_closes = [100.0 + 1.2 * np.sin(i * 0.9) for i in range(44)] + [97.5]
    m15 = make_frame(m15_closes, 0, 900_000)
    m15.loc[m15.index[-1], "low"] = 95.5
    m15.loc[m15.index[-1], "close_time"] = 45 * 900_000 - 1

    m5 = make_frame(list(np.linspace(100.0, 70.0, 35)) + [75.0], 45 * 900_000, 300_000)
    m5.loc[m5.index[-2], ["open", "high", "low", "close"]] = [71.0, 72.0, 68.0, 70.0]
    m5.loc[m5.index[-1], ["open", "high", "low", "close"]] = [71.0, 77.0, 69.0, 75.0]
    return m15, m5


def build_runaway_crash_long_frames():
    """Violent one-way downtrend on M15 (high ADX >= 30) touching Lower BB + M5 bounce."""
    m15_closes = list(np.linspace(200.0, 100.0, 44)) + [94.0]
    m15 = make_frame(m15_closes, 0, 900_000)
    m15.loc[m15.index[-1], "low"] = 90.0
    m15.loc[m15.index[-1], "close_time"] = 45 * 900_000 - 1

    m5 = make_frame(list(np.linspace(100.0, 70.0, 35)) + [75.0], 45 * 900_000, 300_000)
    m5.loc[m5.index[-2], ["open", "high", "low", "close"]] = [71.0, 72.0, 68.0, 70.0]
    m5.loc[m5.index[-1], ["open", "high", "low", "close"]] = [71.0, 77.0, 69.0, 75.0]
    return m15, m5


class FakeFuturesMarket:
    instrument_kind = "USD_M_PERPETUAL"
    market_label = "Fake Binance Futures"
    futures_available = True

    def __init__(self, m15, m5, now_ms=60_000_000):
        self.frames = {"15m": m15, "5m": m5}
        self._now_ms = now_ms

    def universe(self):
        return {
            "now_ms": self._now_ms,
            "info": {"symbols": [{"symbol": "TESTUSDT", "status": "TRADING", "contractType": "PERPETUAL", "quoteAsset": "USDT"}]},
            "tickers": [{"symbol": "TESTUSDT", "quoteVolume": "1000000"}],
        }

    def closed_candles(self, symbol, timeframe, server_ms, limit=60):
        return self.frames[timeframe].copy()


def test_bollinger_rsi_and_adx_math():
    close = pd.Series([100.0] * 19 + [110.0])
    bands = bollinger_bands(close)
    assert bands.iloc[-1].middle == 100.5
    assert bands.iloc[-1].upper > bands.iloc[-1].middle > bands.iloc[-1].lower

    rsi = rsi_wilder(pd.Series(list(np.linspace(100, 70, 30)) + [75.0]))
    assert 0 <= rsi.iloc[-2] <= 30 and rsi.iloc[-1] > rsi.iloc[-2]

    m15_range, _ = build_ranging_long_frames()
    m15_crash, _ = build_runaway_crash_long_frames()
    adx_range = float(adx_wilder(m15_range["high"], m15_range["low"], m15_range["close"]).iloc[-1])
    adx_crash = float(adx_wilder(m15_crash["high"], m15_crash["low"], m15_crash["close"]).iloc[-1])
    assert adx_range < 30.0
    assert adx_crash >= 40.0


def test_bot_b_adx_accepts_ranging_bounce_and_blocks_runaway_trend():
    m15_range, m5_range = build_ranging_long_frames()
    sig_a1 = evaluate_reversal(m15_range, m5_range, "RANGEUSDT")
    sig_b1 = evaluate_reversal_with_adx(m15_range, m5_range, "RANGEUSDT", adx_max=30.0, base_signal=sig_a1)
    assert sig_a1 is not None and sig_a1["direction"] == "LONG"
    assert sig_b1 is not None and sig_b1["bot_id"] == BOT_B_ID and sig_b1["adx_m15"] < 30.0

    m15_crash, m5_crash = build_runaway_crash_long_frames()
    sig_a2 = evaluate_reversal(m15_crash, m5_crash, "CRASHUSDT")
    sig_b2 = evaluate_reversal_with_adx(m15_crash, m5_crash, "CRASHUSDT", adx_max=30.0, base_signal=sig_a2)
    assert sig_a2 is not None and sig_a2["direction"] == "LONG"
    assert sig_b2 is None  # BOT B wisely steps aside during violent trend!


def test_perpetual_margin_sizing_scales_with_leverage():
    r_2x = calculate_position_sizing(100.0, 99.0, 1000.0, ScanSettings(sizing_mode=SIZING_MARGIN_USD, margin_usd=50.0, leverage=2))
    r_20x = calculate_position_sizing(100.0, 99.0, 1000.0, ScanSettings(sizing_mode=SIZING_MARGIN_USD, margin_usd=50.0, leverage=20))
    assert abs(r_20x["qty"] / r_2x["qty"] - 10.0) < 1e-9

    r_pct = calculate_position_sizing(100.0, 99.0, 1000.0, ScanSettings(sizing_mode=SIZING_MARGIN_PCT, margin_pct=10.0, leverage=20))
    assert abs(r_pct["margin_usdt"] - 100.0) < 1e-9 and abs(r_pct["notional_usdt"] - 2000.0) < 1e-9

    fin = trade_financials({
        "entry": 100.0, "quantity": 20.0, "leverage": 20, "direction": "LONG",
        "status": "CLOSED_TP", "mark_price": 102.0, "pnl_usdt": 40.0,
    })
    assert abs(fin["roe_pct"] - 40.0) < 1e-9


def test_dual_bot_scan_with_independent_guardrails_and_winrate(tmp_path):
    m15_range, m5_range = build_ranging_long_frames()
    now_ms = 60_000_000
    store = SimpleStore(tmp_path / "arena_guard.sqlite3", secret_getter=lambda _k: "")

    # BOT A suffered 2 consecutive SL on TESTUSDT -> BOT A is Auto-Muted on TESTUSDT,
    # while BOT B has clean history and MUST still be allowed to enter!
    with store.connect() as conn:
        for idx, closed_at in enumerate((58_000_000, 59_500_000), 1):
            conn.execute(
                "INSERT INTO simple_paper_trades VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"sl-a-{idx}", "TESTUSDT", "LONG", 100.0, 95.0, 110.0, 1.0, 10, 5.0,
                 "CLOSED_SL", closed_at - 300_000, closed_at, closed_at, 95.0, -5.0, 95.0, "USD_M_PERPETUAL"),
            )
        conn.commit()

    market = FakeFuturesMarket(m15_range, m5_range, now_ms=now_ms)
    engine = SimpleTradingEngine(market=market, store=store, root=tmp_path, secret_getter=lambda _k: "")
    rep = engine.scan(ScanSettings(
        symbols=10,
        sizing_mode=SIZING_MARGIN_USD,
        margin_usd=50.0,
        leverage=10,
        send_telegram=False,
        dual_bot_enabled=True,
        adx_max_threshold=30.0,
        guardrails_enabled=True,
        max_consecutive_sl=2,
        mute_hours=24,
    ))
    assert rep["status"] == "COMPLETED"
    assert len(rep["signals_bot_a"]) == 0  # BOT A blocked by its own Level-2 Auto-Mute
    assert len(rep["signals_bot_b"]) == 1  # BOT B entered cleanly!
    assert abs(rep["signals_bot_b"][0]["margin_usdt"] - 50.0) < 1e-9
    assert abs(rep["signals_bot_b"][0]["notional_usdt"] - 500.0) < 1e-9

    snap = store.dashboard_snapshot(1000.0)
    assert snap["arena"]["bot_a"]["losses"] == 2
    assert snap["arena"]["bot_b"]["active"] == 1
    blocked_a = evaluate_pair_guardrails(snap["trades_a"], now_ms, ScanSettings(guardrails_enabled=True, max_consecutive_sl=2), bot_id=BOT_A_ID)
    blocked_b = evaluate_pair_guardrails(snap["trades_b"], now_ms, ScanSettings(guardrails_enabled=True, max_consecutive_sl=2), bot_id=BOT_B_ID)
    assert "TESTUSDT" in blocked_a and blocked_a["TESTUSDT"]["level"] == 2
    assert "TESTUSDT" not in blocked_b


def test_step_trailing_stop_and_isolated_liquidation(tmp_path):
    store = SimpleStore(tmp_path / "trail_liq.sqlite3", secret_getter=lambda _k: "")
    engine = SimpleTradingEngine(market=object(), store=store, root=tmp_path, secret_getter=lambda _k: "")

    trade = {
        "signal_id": "trail-b-1", "bot_id": BOT_B_ID, "symbol": "TESTUSDT", "direction": "LONG",
        "entry": 100.0, "stop": 95.0, "target": 115.0, "quantity": 2.0, "leverage": 2, "risk_usdt": 10.0,
        "status": "OPEN", "opened_ms": 299_999, "updated_ms": 299_999,
        "closed_ms": None, "exit_price": None, "pnl_usdt": 0.0, "mark_price": 100.0,
    }
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO simple_paper_trades_b VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("trail-b-1", "TESTUSDT", "LONG", 100.0, 95.0, 115.0, 2.0, 2, 10.0,
             "OPEN", 299_999, 299_999, None, None, 0.0, 100.0, "USD_M_PERPETUAL"),
        )
        conn.commit()
    bars = pd.DataFrame([
        {"open_time": 300_000, "close_time": 599_999, "open": 100.0, "high": 105.2, "low": 99.0, "close": 104.5},
        {"open_time": 600_000, "close_time": 899_999, "open": 104.5, "high": 108.0, "low": 103.0, "close": 106.0},
        {"open_time": 900_000, "close_time": 1_199_999, "open": 106.0, "high": 106.5, "low": 102.0, "close": 103.0},
    ])
    engine._monitor_trade(trade, bars, trailing_stop_enabled=True)
    saved = store.paper_trades(5, bot_id=BOT_B_ID)[0]
    assert saved["status"] == "CLOSED_TRAIL_TP"
    assert abs(saved["pnl_usdt"] - 5.0) < 1e-9

    # Isolated liquidation cap at 20x
    trade_liq = {
        "signal_id": "liq-a-1", "bot_id": BOT_A_ID, "symbol": "LIQUSDT", "direction": "LONG",
        "entry": 100.0, "stop": 92.0, "target": 116.0, "quantity": 10.0, "leverage": 20, "risk_usdt": 80.0,
        "status": "OPEN", "opened_ms": 299_999, "updated_ms": 299_999,
        "closed_ms": None, "exit_price": None, "pnl_usdt": 0.0, "mark_price": 100.0,
    }
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO simple_paper_trades VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("liq-a-1", "LIQUSDT", "LONG", 100.0, 92.0, 116.0, 10.0, 20, 80.0,
             "OPEN", 299_999, 299_999, None, None, 0.0, 100.0, "USD_M_PERPETUAL"),
        )
        conn.commit()
    crash_bar = pd.DataFrame([{"open_time": 300_000, "close_time": 599_999, "open": 100.0, "high": 100.5, "low": 91.0, "close": 93.0}])
    engine._monitor_trade(trade_liq, crash_bar, trailing_stop_enabled=True)
    saved_liq = store.paper_trades(5, bot_id=BOT_A_ID)[0]
    assert saved_liq["status"] == "CLOSED_LIQ"
    assert abs(saved_liq["pnl_usdt"] - (-50.0)) < 1e-9


def test_fast_parallel_scan_skips_m5_when_no_m15_touch(tmp_path):
    m15_hit, m5_hit = build_ranging_long_frames()
    m15_flat = make_frame([100.0 + 0.05 * np.sin(i / 2) for i in range(45)], 0, 900_000)
    m15_flat["high"] = m15_flat["close"] + 0.02
    m15_flat["low"] = m15_flat["close"] - 0.02

    class CountingMarket:
        instrument_kind = "USD_M_PERPETUAL"
        market_label = "Mock Fast Futures"
        futures_available = True

        def __init__(self):
            self.lock = threading.Lock()
            self.m15_calls = 0
            self.m5_calls = 0

        def universe(self):
            syms = [f"COIN{i}USDT" for i in range(12)]
            return {
                "now_ms": 60_000_000,
                "info": {"symbols": [{"symbol": s, "status": "TRADING", "contractType": "PERPETUAL", "quoteAsset": "USDT"} for s in syms]},
                "tickers": [{"symbol": s, "quoteVolume": str(1000000 - i)} for i, s in enumerate(syms)],
            }

        def closed_candles(self, symbol, timeframe, server_ms, limit=60):
            _t.sleep(0.02)
            with self.lock:
                if timeframe == "15m":
                    self.m15_calls += 1
                else:
                    self.m5_calls += 1
            if timeframe == "15m":
                return m15_hit.copy() if symbol == "COIN0USDT" else m15_flat.copy()
            return m5_hit.copy()

    market = CountingMarket()
    store = SimpleStore(tmp_path / "fast_arena.sqlite3", secret_getter=lambda _k: "")
    engine = SimpleTradingEngine(market=market, store=store, root=tmp_path, secret_getter=lambda _k: "")
    rep = engine.scan(ScanSettings(symbols=12, send_telegram=False, dual_bot_enabled=True))
    assert rep["status"] == "COMPLETED"
    assert market.m15_calls == 12
    assert market.m5_calls == 1
    assert len(rep["signals_bot_a"]) == 1
    assert len(rep["signals_bot_b"]) == 1
    assert rep["duration_seconds"] < 0.5


def test_repair_postgres_signals_table_and_supabase_rest_restore(tmp_path):
    from futures.db_backend import SupabaseStateSync

    executed = []

    class FakeCur:
        def __init__(self, rows):
            self._rows = rows
        def fetchall(self):
            return self._rows

    class FakePg:
        is_postgres = True
        def execute(self, sql, params=()):
            executed.append(sql)
            if "information_schema.columns" in sql:
                return FakeCur([("signal_id",), ("simple_coinagent_paper_status",)])
            return FakeCur([])

    SimpleStore._repair_postgres_signals_table(FakePg(), "simple_signals_b")
    assert any('ALTER TABLE public.simple_signals_b RENAME COLUMN "simple_coinagent_paper_status" TO paper_status' in s for s in executed)

    remote_db = {}

    def fake_transport(req, timeout=8):
        if req.get_method() == "POST":
            body = json.loads(req.data.decode("utf-8"))
            remote_db[body["namespace"]] = body
            return 201, b"[]"
        for ns, row in remote_db.items():
            if ns in req.full_url:
                return 200, json.dumps([row]).encode("utf-8")
        return 200, b"[]"

    sync1 = SupabaseStateSync("https://example.supabase.co", "key", transport=fake_transport)
    m15, m5 = build_ranging_long_frames()
    store1 = SimpleStore(tmp_path / "r1.sqlite3", secret_getter=lambda _k: "", supabase_sync=sync1)
    eng1 = SimpleTradingEngine(market=FakeFuturesMarket(m15, m5), store=store1, root=tmp_path, secret_getter=lambda _k: "")
    eng1.scan(ScanSettings(symbols=10, initial_equity=1500.0, send_telegram=False, dual_bot_enabled=True))

    sync2 = SupabaseStateSync("https://example.supabase.co", "key", transport=fake_transport)
    store2 = SimpleStore(tmp_path / "r2.sqlite3", secret_getter=lambda _k: "", supabase_sync=sync2)
    assert store2.restored_from_supabase is True
    assert len(store2.active_trades(BOT_A_ID)) == 1
    assert len(store2.active_trades(BOT_B_ID)) == 1
