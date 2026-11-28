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
    m5.loc[m5.index[-2], ["open", "high", "low", "close"]] = [70.2, 70.5, 69.8, 70.0]
    m5.loc[m5.index[-1], ["open", "high", "low", "close"]] = [70.1, 70.8, 69.9, 70.6]
    return m15, m5


def build_runaway_crash_long_frames():
    """Violent one-way downtrend on M15 (high ADX >= 30) touching Lower BB + M5 bounce."""
    m15_closes = list(np.linspace(200.0, 100.0, 44)) + [94.0]
    m15 = make_frame(m15_closes, 0, 900_000)
    m15.loc[m15.index[-1], "low"] = 90.0
    m15.loc[m15.index[-1], "close_time"] = 45 * 900_000 - 1

    m5 = make_frame(list(np.linspace(100.0, 70.0, 35)) + [75.0], 45 * 900_000, 300_000)
    m5.loc[m5.index[-2], ["open", "high", "low", "close"]] = [70.2, 70.5, 69.8, 70.0]
    m5.loc[m5.index[-1], ["open", "high", "low", "close"]] = [70.1, 70.8, 69.9, 70.6]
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


def test_sl_range_filter_and_auto_leverage_anti_liquidation(tmp_path):
    from simple_engine import check_sl_range, compute_safe_leverage, isolated_liquidation_price

    # 1. SL% Range Filter [0.25%, 2.0%]
    s_default = ScanSettings(leverage=20, sl_filter_enabled=True, min_sl_pct=0.25, max_sl_pct=2.0, auto_leverage_enabled=True, max_sl_roe_pct=30.0)
    ok_tight, pct_tight, reason_tight = check_sl_range(100.0, 99.85, s_default)  # 0.15% < 0.25%
    assert not ok_tight and reason_tight == "SL_TOO_TIGHT" and abs(pct_tight - 0.15) < 1e-6

    ok_good, pct_good, reason_good = check_sl_range(100.0, 99.0, s_default)  # 1.00%
    assert ok_good and reason_good == "OK" and abs(pct_good - 1.0) < 1e-6

    ok_wide, pct_wide, reason_wide = check_sl_range(100.0, 97.5, s_default)  # 2.50% > 2.0%
    assert not ok_wide and reason_wide == "SL_TOO_WIDE" and abs(pct_wide - 2.5) < 1e-6

    # 2. Auto-Leverage scales down smoothly when SL is wide
    # At 20x, max_sl_roe_pct=30%:
    # - SL 1.0% -> stays 20x (20% ROE)
    lev1, adj1 = compute_safe_leverage(100.0, 99.0, 20, True, 30.0)
    assert lev1 == 20 and adj1 is False

    # - SL 2.0% -> drops to 15x (30% ROE)
    lev2, adj2 = compute_safe_leverage(100.0, 98.0, 20, True, 30.0)
    assert lev2 == 15 and adj2 is True

    # - WLFIUSDT case (Entry 0.02683, SL 0.02487 -> 7.31% SL, even if max_sl_pct is off):
    #   Auto-leverage drops 20x -> 4x, liquidation is at 0.02016 (24.9% away), so SL at 0.02487 is 100% safe!
    lev_wlfi, adj_wlfi = compute_safe_leverage(0.02683, 0.02487, 20, True, 30.0)
    assert lev_wlfi == 4 and adj_wlfi is True
    liq_wlfi = isolated_liquidation_price(0.02683, "LONG", lev_wlfi)
    assert 0.02487 > liq_wlfi  # SL triggers LONG before liquidation!

    # 3. Hard anti-liq guard when auto_leverage is disabled
    s_no_autolev = ScanSettings(leverage=20, sl_filter_enabled=False, auto_leverage_enabled=False)
    ok_liq, _, reason_liq = check_sl_range(0.02683, 0.02487, s_no_autolev)
    assert not ok_liq and reason_liq == "SL_NEAR_LIQ"

    # 4. End-to-end scan records reduced effective leverage (20x -> 15x on 2.0% SL)
    m15, m5 = build_ranging_long_frames()
    # Set M5 candles so Entry = 70.6, SL = 69.2 (~1.983% SL -> within 0.25%-2.0%, triggers 20x -> 15x!)
    m5.loc[m5.index[-2], ["open", "high", "low", "close"]] = [70.0, 70.4, 69.2, 69.9]
    m5.loc[m5.index[-1], ["open", "high", "low", "close"]] = [70.0, 70.8, 69.5, 70.6]
    store = SimpleStore(tmp_path / "autolev.sqlite3", secret_getter=lambda _k: "")
    engine = SimpleTradingEngine(market=FakeFuturesMarket(m15, m5), store=store, root=tmp_path, secret_getter=lambda _k: "")
    rep = engine.scan(ScanSettings(
        symbols=10, sizing_mode=SIZING_MARGIN_USD, margin_usd=50.0, leverage=20,
        sl_filter_enabled=True, min_sl_pct=0.25, max_sl_pct=2.0,
        auto_leverage_enabled=True, max_sl_roe_pct=30.0, send_telegram=False, dual_bot_enabled=True,
    ))
    assert rep["sl_filtered"] == 0
    assert len(rep["signals_bot_a"]) == 1
    assert rep["signals_bot_a"][0]["leverage"] == 15
    assert rep["signals_bot_a"][0]["leverage_adjusted"] is True
    assert store.active_trades(BOT_A_ID)[0]["leverage"] == 15

    # 5. End-to-end scan filters out too-tight SL (< 0.25%)
    m5_tight = m5.copy()
    m5_tight.loc[m5_tight.index[-2], ["open", "high", "low", "close"]] = [70.50, 70.58, 70.49, 70.52]
    m5_tight.loc[m5_tight.index[-1], ["open", "high", "low", "close"]] = [70.53, 70.62, 70.51, 70.60]  # SL=70.49 -> 0.156%
    store2 = SimpleStore(tmp_path / "sl_tight.sqlite3", secret_getter=lambda _k: "")
    engine2 = SimpleTradingEngine(market=FakeFuturesMarket(m15, m5_tight), store=store2, root=tmp_path, secret_getter=lambda _k: "")
    rep2 = engine2.scan(ScanSettings(
        symbols=10, leverage=20, sl_filter_enabled=True, min_sl_pct=0.25, max_sl_pct=2.0,
        auto_leverage_enabled=True, send_telegram=False, dual_bot_enabled=True,
    ))
    assert rep2["sl_filtered"] == 1
    assert rep2["signals"] == []


def test_30day_antigorengan_ban_in_dual_bot_arena(tmp_path):
    m15, m5 = build_ranging_long_frames()

    # 1. 24h Pump/Dump >= 25% auto-bans symbol for 30 days before fetching candles
    class PumpMarket(FakeFuturesMarket):
        def universe(self):
            u = super().universe()
            u["tickers"][0]["priceChangePercent"] = "34.2"
            return u

    st1 = SimpleStore(tmp_path / "ar_ban1.sqlite3", secret_getter=lambda _k: "")
    eng1 = SimpleTradingEngine(market=PumpMarket(m15, m5), store=st1, root=tmp_path, secret_getter=lambda _k: "")
    rep1 = eng1.scan(ScanSettings(symbols=10, send_telegram=False, spike_ban_enabled=True, max_24h_change_pct=25.0, ban_days=30))
    assert rep1["signals"] == []
    assert rep1["ban_skipped"] == 1
    assert "TESTUSDT" in rep1["newly_banned"]
    assert st1.active_bans_map(now_ms=60_000_000)["TESTUSDT"]["reason"] == "PUMP_DUMP_24H"

    # 2. M15 bandar spike >= 8% auto-bans symbol for 30 days
    m15_sp = m15.copy()
    m15_sp.loc[m15_sp.index[-4], "low"] = 90.0
    m15_sp.loc[m15_sp.index[-4], "high"] = 100.0  # 11.1% spike
    st2 = SimpleStore(tmp_path / "ar_ban2.sqlite3", secret_getter=lambda _k: "")
    eng2 = SimpleTradingEngine(market=FakeFuturesMarket(m15_sp, m5), store=st2, root=tmp_path, secret_getter=lambda _k: "")
    rep2 = eng2.scan(ScanSettings(symbols=10, send_telegram=False, spike_ban_enabled=True, max_m15_spike_pct=8.0, ban_days=30))
    assert rep2["signals"] == []
    assert "TESTUSDT" in rep2["newly_banned"]
    assert st2.active_bans_map(now_ms=60_000_000)["TESTUSDT"]["reason"] == "SPIKE_M15"

    # 3. Level-3 SL Repeat (3x total SL in 7 days even with a WIN in between) + Manual Ban/Unban
    st3 = SimpleStore(tmp_path / "ar_ban3.sqlite3", secret_getter=lambda _k: "")
    now_ms = 60_000_000
    with st3.connect() as conn:
        for idx, (st_code, pnl, ts_c) in enumerate([
            ("CLOSED_SL", -5.0, now_ms - 1_000_000),
            ("CLOSED_TP", 10.0, now_ms - 2_000_000),
            ("CLOSED_SL", -5.0, now_ms - 3_000_000),
            ("CLOSED_SL", -5.0, now_ms - 4_000_000),
        ], 1):
            conn.execute(
                "INSERT INTO simple_paper_trades VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"t-{idx}", "TESTUSDT", "LONG", 100.0, 99.0, 102.0, 1.0, 10, 1.0,
                 st_code, ts_c - 60_000, ts_c, ts_c, 99.0, pnl, 99.0, "USD_M_PERPETUAL"),
            )
        conn.commit()
    eng3 = SimpleTradingEngine(market=FakeFuturesMarket(m15, m5, now_ms=now_ms), store=st3, root=tmp_path, secret_getter=lambda _k: "")
    rep3 = eng3.scan(ScanSettings(symbols=10, send_telegram=False, max_sl_7d_for_ban=3, ban_days=30))
    assert rep3["signals"] == []
    assert "TESTUSDT" in st3.active_bans_map(now_ms=now_ms)
    assert st3.unban_symbol("TESTUSDT") is True
    assert "TESTUSDT" not in st3.active_bans_map(now_ms=now_ms)
