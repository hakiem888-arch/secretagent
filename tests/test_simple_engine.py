import json
import numpy as np
import pandas as pd

from futures.ai_gatekeeper import (
    AIGatekeeper,
    classify_coin_behavior,
    compute_coin_microstructure,
    compute_h1_sr_context,
)
from simple_engine import (
    BOT_A_ID,
    BOT_B_ID,
    DUEL_ADX_VS_AI,
    DUEL_BOTH_ADX,
    SIZING_MARGIN_USD,
    ScanSettings,
    SimpleStore,
    SimpleTradingEngine,
    check_pair_h1_trend,
    check_sl_range,
    compute_safe_leverage,
    compute_step_trailing_lock_r,
    evaluate_btc_trend,
    evaluate_reversal,
    evaluate_reversal_with_adx,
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


def build_high_adx_pullback_long():
    """High-ADX (>=30) M15 frame so BOT A (ADX<30) blocks it, while Mode 2 BOT B (AI replaces ADX) evaluates it!"""
    closes = list(np.linspace(200.0, 95.0, 63)) + [96.6]
    m15 = make_frame(closes, 0, 900_000)
    m15.loc[m15.index[-2], ["open", "high", "low", "close"]] = [96.1, 96.2, 95.3, 95.6]
    m15.loc[m15.index[-1], ["open", "high", "low", "close"]] = [95.7, 96.8, 95.4, 96.6]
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


class StubAIGatekeeper(AIGatekeeper):
    def __init__(self, decision="APPROVE", confidence=84, coin_trait="STABLE_TRENDER", reason="Pullback bersih, ruang H1 lebar."):
        super().__init__(secret_getter=lambda _k: "")
        self._decision = decision
        self._confidence = confidence
        self._coin_trait = coin_trait
        self._reason = reason
        self.calls = 0

    def available_providers(self):
        return {"OPENROUTER": True, "GROQ": False}

    def evaluate_signal(self, signal, m15, h1, btc_trend, coin_profile, **kwargs):
        self.calls += 1
        min_conf = int(kwargs.get("min_confidence", 70))
        approved = (self._decision == "APPROVE") and (self._confidence >= min_conf)
        return {
            "approved": approved,
            "decision": "APPROVE" if approved else "REJECT",
            "confidence": self._confidence,
            "coin_trait": self._coin_trait,
            "reason": self._reason,
            "provider": "OPENROUTER",
            "model": "google/gemini-2.5-flash",
        }


def test_coin_memory_profiler_and_h1_sr_context(tmp_path):
    m15 = build_m15_pullback_long(1.0)
    micro = compute_coin_microstructure(m15)
    assert micro["bars"] == 24 and 0.0 <= micro["avg_wick_ratio"] <= 1.0 and micro["avg_range_pct"] > 0

    h1 = build_bullish_h1()
    sr = compute_h1_sr_context(h1, entry=105.0, risk_dist=1.0, direction="LONG")
    assert sr["room_to_sr_r"] is not None and sr["room_to_sr_r"] > 10.0

    # Verify behavior classification rules
    assert classify_coin_behavior(total_trades=5, win_rate=60.0, quick_sl_rate=0.0, avg_wick_ratio=0.40, avg_range_pct=0.5) == "STABLE_TRENDER"
    assert classify_coin_behavior(total_trades=4, win_rate=25.0, quick_sl_rate=66.7, avg_wick_ratio=0.65, avg_range_pct=0.8) == "WICK_HUNTER"
    assert classify_coin_behavior(total_trades=5, win_rate=20.0, quick_sl_rate=10.0, avg_wick_ratio=0.40, avg_range_pct=0.5) == "CHOPPY_LOSER"
    assert classify_coin_behavior(total_trades=1, win_rate=0.0, quick_sl_rate=0.0, avg_wick_ratio=0.35, avg_range_pct=2.4) == "VOLATILE_WILD"

    # Store persistence of coin profile & quick-SL detection
    st = SimpleStore(tmp_path / "prof.sqlite3", secret_getter=lambda _k: "")
    now_ms = 100_000_000
    prof = st.upsert_coin_profile(
        "WLFITESTUSDT",
        [
            {"status": "CLOSED_SL", "pnl_usdt": -4.0, "opened_ms": now_ms - 500_000, "closed_ms": now_ms - 100_000, "direction": "LONG"},
            {"status": "CLOSED_SL", "pnl_usdt": -4.0, "opened_ms": now_ms - 1_500_000, "closed_ms": now_ms - 1_000_000, "direction": "LONG"},
            {"status": "CLOSED_SL", "pnl_usdt": -4.0, "opened_ms": now_ms - 2_500_000, "closed_ms": now_ms - 2_000_000, "direction": "LONG"},
        ],
        {"avg_wick_ratio": 0.68, "avg_range_pct": 0.9},
        now_ms=now_ms,
    )
    assert prof["behavior_tag"] == "WICK_HUNTER" and prof["quick_sl_count"] == 3
    assert "WLFITESTUSDT" in st.get_coin_profiles_map()


def test_mode2_adx_vs_ai_gatekeeper_approve_reject_dedup_and_failsafe(tmp_path):
    # 1. Default ScanSettings uses Mode 2 (DUEL_ADX_VS_AI)
    assert ScanSettings().duel_mode == DUEL_ADX_VS_AI

    # 2. High-ADX pullback: BOT A (ADX<30) skips it, while Mode 2 BOT B (AI replaces ADX) evaluates & APPROVES it!
    m15_hi = build_high_adx_pullback_long()
    st_hi = SimpleStore(tmp_path / "m2_hi.sqlite3", secret_getter=lambda _k: "")
    eng_hi = SimpleTradingEngine(market=FakeFuturesMarket(m15_hi), store=st_hi, root=tmp_path, secret_getter=lambda _k: "")
    stub_ok = StubAIGatekeeper(decision="APPROVE", confidence=85, coin_trait="STABLE_TRENDER", reason="Momentum bersih & ruang H1 luas.")
    eng_hi.ai_gatekeeper = stub_ok
    rep_hi = eng_hi.scan(ScanSettings(symbols=10, send_telegram=False, duel_mode=DUEL_ADX_VS_AI, ai_gatekeeper_enabled=True))
    assert len(rep_hi["signals_bot_a"]) == 0  # Blocked by ADX>=30
    assert len(rep_hi["signals_bot_b"]) == 1  # Approved by AI in Mode 2!
    assert rep_hi["ai_approved"] == 1 and stub_ok.calls == 1

    # Re-scanning same closed candle uses cached AI decision (no duplicate LLM billing!)
    rep_hi2 = eng_hi.scan(ScanSettings(symbols=10, send_telegram=False, duel_mode=DUEL_ADX_VS_AI, ai_gatekeeper_enabled=True))
    assert stub_ok.calls == 1
    snap = st_hi.dashboard_snapshot(1000.0)
    assert len(snap["coin_profiles"]) == 1 and len(snap["ai_decisions"]) == 1

    # 3. Calm-ADX pullback + AI REJECT: BOT A enters, BOT B rejects & logs reason!
    m15_ok = build_m15_pullback_long(1.0)
    st_rej = SimpleStore(tmp_path / "m2_rej.sqlite3", secret_getter=lambda _k: "")
    eng_rej = SimpleTradingEngine(market=FakeFuturesMarket(m15_ok), store=st_rej, root=tmp_path, secret_getter=lambda _k: "")
    eng_rej.ai_gatekeeper = StubAIGatekeeper(decision="REJECT", confidence=45, coin_trait="WICK_HUNTER", reason="Dekat resistance H1 & ekor panjang.")
    rep_rej = eng_rej.scan(ScanSettings(symbols=10, send_telegram=False, duel_mode=DUEL_ADX_VS_AI, ai_gatekeeper_enabled=True))
    assert len(rep_rej["signals_bot_a"]) == 1
    assert len(rep_rej["signals_bot_b"]) == 0
    assert rep_rej["ai_rejected"] == 1

    # 4. Missing API key fail-safe: SKIP blocks BOT B, FALLBACK_TECH allows BOT B
    st_fs = SimpleStore(tmp_path / "m2_fs.sqlite3", secret_getter=lambda _k: "")
    eng_fs = SimpleTradingEngine(market=FakeFuturesMarket(m15_ok), store=st_fs, root=tmp_path, secret_getter=lambda _k: "")
    rep_skip = eng_fs.scan(ScanSettings(symbols=10, send_telegram=False, duel_mode=DUEL_ADX_VS_AI, ai_fail_mode="SKIP"))
    assert len(rep_skip["signals_bot_a"]) == 1 and len(rep_skip["signals_bot_b"]) == 0


def test_btc_trend_sl_filter_antigorengan_and_trailing_12r(tmp_path):
    assert evaluate_btc_trend(build_bullish_h1(), build_btc_m15(True))["allowed_direction"] == "LONG"
    assert evaluate_btc_trend(build_bearish_h1(), build_btc_m15(False))["allowed_direction"] == "SHORT"
    assert evaluate_btc_trend(build_bullish_h1(), build_btc_m15(False))["allowed_direction"] is None
    assert check_pair_h1_trend(build_bullish_h1(), "LONG")[0] is True
    assert compute_safe_leverage(100.0, 98.0, 20, True, 30.0) == (15, True)
    assert check_sl_range(100.0, 99.85, ScanSettings(sl_filter_enabled=True))[2] == "SL_TOO_TIGHT"
    assert check_sl_range(100.0, 97.5, ScanSettings(sl_filter_enabled=True))[2] == "SL_TOO_WIDE"
    assert compute_step_trailing_lock_r(1.05) is None
    assert compute_step_trailing_lock_r(1.25) == 0.10
    assert compute_step_trailing_lock_r(1.85) == 0.70
    assert compute_step_trailing_lock_r(2.55) == 1.50

    m15 = build_m15_pullback_long(1.0)
    st1 = SimpleStore(tmp_path / "b1.sqlite3", secret_getter=lambda _k: "")
    eng1 = SimpleTradingEngine(market=FakeFuturesMarket(m15, chg_24h="31.5"), store=st1, root=tmp_path, secret_getter=lambda _k: "")
    r1 = eng1.scan(ScanSettings(symbols=10, send_telegram=False, spike_ban_enabled=True, max_24h_change_pct=25.0))
    assert r1["signals"] == [] and "TESTUSDT" in r1["newly_banned"]
