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
    check_pair_h1_trend,
    check_sl_range,
    compute_safe_leverage,
    compute_step_trailing_lock_r,
    evaluate_btc_trend,
    evaluate_pair_guardrails,
    evaluate_reversal,
    evaluate_reversal_with_adx,
    isolated_liquidation_price,
    rsi_wilder,
    trade_financials,
)


def make_frame(closes, start_ms, step_ms):
    rows = []
    for i, close in enumerate(closes):
        open_price = close + (0.05 if i % 2 == 0 else -0.05)
        rows.append({
            "open_time": start_ms + i * step_ms,
            "close_time": start_ms + (i + 1) * step_ms - 1,
            "open": open_price,
            "high": max(open_price, close) + 0.15,
            "low": min(open_price, close) - 0.15,
            "close": close,
            "volume": 200.0,
        })
    return pd.DataFrame(rows)


def build_bullish_h1():
    return make_frame(list(np.linspace(80.0, 120.0, 65)), 0, 3_600_000)


def build_bearish_h1():
    return make_frame(list(np.linspace(120.0, 80.0, 65)), 0, 3_600_000)


def build_btc_m15(bullish=True):
    closes = list(np.linspace(59000.0, 61000.0, 65)) if bullish else list(np.linspace(61000.0, 59000.0, 65))
    return make_frame(closes, 0, 900_000)


def build_m15_pullback_long(sl_pct_target: float = 1.0):
    closes = [100.0 + 0.8 * np.sin(i * 0.7) for i in range(55)]
    pullback = [99.6, 99.1, 98.5, 98.0, 97.4, 96.8, 96.2, 95.6]
    entry = 96.6
    m15 = make_frame(closes + pullback + [entry], 0, 900_000)
    stop = round(entry * (1.0 - sl_pct_target / 100.0), 4)
    m15.loc[m15.index[-2], ["open", "high", "low", "close"]] = [96.1, 96.2, stop, 95.6]
    m15.loc[m15.index[-1], ["open", "high", "low", "close"]] = [95.7, 96.8, stop + 0.05, entry]
    return m15


def build_runaway_crash_m15():
    closes = list(np.linspace(200.0, 95.0, 63)) + [96.6]
    m15 = make_frame(closes, 0, 900_000)
    m15.loc[m15.index[-2], ["open", "high", "low", "close"]] = [96.1, 96.2, 95.0, 95.6]
    m15.loc[m15.index[-1], ["open", "high", "low", "close"]] = [95.7, 96.8, 95.1, 96.6]
    return m15


class FakeFuturesMarket:
    instrument_kind = "USD_M_PERPETUAL"
    market_label = "Fake Binance Futures"
    futures_available = True

    def __init__(self, m15, h1=None, *, btc_h1=None, btc_m15=None, now_ms=70_000_000, chg_24h="2.5"):
        self.m15 = m15
        self.h1 = h1 if h1 is not None else build_bullish_h1()
        self.btc_h1 = btc_h1 if btc_h1 is not None else build_bullish_h1()
        self.btc_m15 = btc_m15 if btc_m15 is not None else build_btc_m15(True)
        self._now_ms = now_ms
        self._chg_24h = chg_24h

    def universe(self):
        return {
            "now_ms": self._now_ms,
            "info": {"symbols": [{"symbol": "TESTUSDT", "status": "TRADING", "contractType": "PERPETUAL", "quoteAsset": "USDT"}]},
            "tickers": [{"symbol": "TESTUSDT", "quoteVolume": "1000000", "priceChangePercent": self._chg_24h}],
        }

    def closed_candles(self, symbol, timeframe, server_ms, limit=70):
        if symbol == "BTCUSDT":
            return self.btc_h1.copy() if timeframe == "1h" else self.btc_m15.copy()
        return self.h1.copy() if timeframe == "1h" else self.m15.copy()


def test_btc_trend_m15_pullback_and_adx_duel():
    assert evaluate_btc_trend(build_bullish_h1(), build_btc_m15(True))["allowed_direction"] == "LONG"
    assert evaluate_btc_trend(build_bearish_h1(), build_btc_m15(False))["allowed_direction"] == "SHORT"
    assert evaluate_btc_trend(build_bullish_h1(), build_btc_m15(False))["allowed_direction"] is None
    assert check_pair_h1_trend(build_bullish_h1(), "LONG")[0] is True
    assert check_pair_h1_trend(build_bearish_h1(), "LONG")[0] is False

    m15_ok = build_m15_pullback_long(1.0)
    sig_a = evaluate_reversal(m15_ok, symbol="TESTUSDT", allowed_direction="LONG")
    sig_b = evaluate_reversal_with_adx(m15_ok, symbol="TESTUSDT", adx_max=30.0, base_signal=sig_a)
    assert sig_a is not None and sig_b is not None and sig_b["bot_id"] == BOT_B_ID
    assert evaluate_reversal(m15_ok, symbol="TESTUSDT", allowed_direction="SHORT") is None

    # Runaway crash: BOT A might see bounce, BOT B blocks due to ADX >= 30
    m15_crash = build_runaway_crash_m15()
    sig_a_c = evaluate_reversal(m15_crash, symbol="CRASHUSDT", allowed_direction="LONG")
    assert sig_a_c is not None
    assert evaluate_reversal_with_adx(m15_crash, symbol="CRASHUSDT", adx_max=30.0, base_signal=sig_a_c) is None


def test_dual_bot_scan_btc_neutral_h1_guardrails_and_trailing_12r(tmp_path):
    m15 = build_m15_pullback_long(1.9)  # 1.9% SL -> auto-lev 20x -> 15x

    # 1. BTC NEUTRAL -> blocks new entries completely
    st_chop = SimpleStore(tmp_path / "chop.sqlite3", secret_getter=lambda _k: "")
    eng_chop = SimpleTradingEngine(
        market=FakeFuturesMarket(m15, btc_h1=build_bullish_h1(), btc_m15=build_btc_m15(False)),
        store=st_chop, root=tmp_path, secret_getter=lambda _k: "",
    )
    r_chop = eng_chop.scan(ScanSettings(symbols=10, send_telegram=False))
    assert r_chop["signals"] == [] and r_chop["btc_trend"]["regime"] == "NEUTRAL"

    # 2. BTC BULLISH + Pair H1 BULLISH -> Both bots enter with Auto-Lev 15x, NO M5 fetched!
    st_ok = SimpleStore(tmp_path / "ok.sqlite3", secret_getter=lambda _k: "")
    eng_ok = SimpleTradingEngine(market=FakeFuturesMarket(m15), store=st_ok, root=tmp_path, secret_getter=lambda _k: "")
    r_ok = eng_ok.scan(ScanSettings(symbols=10, sizing_mode=SIZING_MARGIN_USD, margin_usd=50.0, leverage=20, send_telegram=False))
    assert len(r_ok["signals_bot_a"]) == 1 and len(r_ok["signals_bot_b"]) == 1
    assert r_ok["signals_bot_b"][0]["leverage"] == 15
    assert r_ok["h1_checked"] == 1 and r_ok["m5_fetched"] == 0

    # 3. Step-R Trailing Stop starts at +1.2R (not +1.0R!)
    assert compute_step_trailing_lock_r(1.05) is None
    assert compute_step_trailing_lock_r(1.25) == 0.10
    assert compute_step_trailing_lock_r(1.85) == 0.70
    assert compute_step_trailing_lock_r(2.55) == 1.50


def test_30day_antigorengan_and_sl_filter_and_auto_leverage(tmp_path):
    m15 = build_m15_pullback_long(1.0)
    st1 = SimpleStore(tmp_path / "b1.sqlite3", secret_getter=lambda _k: "")
    eng1 = SimpleTradingEngine(market=FakeFuturesMarket(m15, chg_24h="31.5"), store=st1, root=tmp_path, secret_getter=lambda _k: "")
    r1 = eng1.scan(ScanSettings(symbols=10, send_telegram=False, spike_ban_enabled=True, max_24h_change_pct=25.0))
    assert r1["signals"] == [] and "TESTUSDT" in r1["newly_banned"]

    m15_sp = m15.copy()
    m15_sp.loc[m15_sp.index[-5], "low"] = 85.0
    m15_sp.loc[m15_sp.index[-5], "high"] = 96.0  # 12.9% spike
    st2 = SimpleStore(tmp_path / "b2.sqlite3", secret_getter=lambda _k: "")
    eng2 = SimpleTradingEngine(market=FakeFuturesMarket(m15_sp), store=st2, root=tmp_path, secret_getter=lambda _k: "")
    r2 = eng2.scan(ScanSettings(symbols=10, send_telegram=False, spike_ban_enabled=True, max_m15_spike_pct=8.0))
    assert r2["signals"] == [] and "TESTUSDT" in r2["newly_banned"]

    assert compute_safe_leverage(100.0, 98.0, 20, True, 30.0) == (15, True)
    assert check_sl_range(100.0, 99.85, ScanSettings(sl_filter_enabled=True))[2] == "SL_TOO_TIGHT"
    assert check_sl_range(100.0, 97.5, ScanSettings(sl_filter_enabled=True))[2] == "SL_TOO_WIDE"
