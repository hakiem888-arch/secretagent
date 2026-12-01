"""AI Signal Gatekeeper & Coin Memory Profiler for CoinAgentX Dual-Bot AI Arena (v7.2.0).

Supports:
- OpenRouter API (default: google/gemini-2.5-flash) via OPENROUTER_API_KEY
- Groq API (default: llama-3.3-70b-versatile) via GROQ_API_KEY
- Automatic failover if both keys are configured
- Zero-token deterministic Coin Memory Profiler (wick ratio, volatility, quick-SL rate, behavior tag)
"""
from __future__ import annotations

import json
import math
import os
import re
from typing import Any

import numpy as np
import pandas as pd
import requests

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

DEFAULT_OPENROUTER_MODEL = "google/gemini-2.5-flash"
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"


def compute_coin_microstructure(m15: pd.DataFrame | None, lookback: int = 24) -> dict:
    """Compute M15 candle microstructure (wick behavior & volatility) with 0 API tokens."""
    base = {
        "avg_wick_ratio": 0.0,
        "upper_wick_ratio": 0.0,
        "lower_wick_ratio": 0.0,
        "avg_range_pct": 0.0,
        "max_spike_pct": 0.0,
        "bars": 0,
    }
    if m15 is None or len(m15) == 0 or not {"open", "high", "low", "close"}.issubset(m15.columns):
        return base

    recent = m15.tail(max(1, int(lookback))).copy()
    o = pd.to_numeric(recent["open"], errors="coerce")
    h = pd.to_numeric(recent["high"], errors="coerce")
    l = pd.to_numeric(recent["low"], errors="coerce")
    c = pd.to_numeric(recent["close"], errors="coerce")
    valid = (o > 0) & (h > 0) & (l > 0) & (c > 0) & (h >= l)
    if not valid.any():
        return base

    o, h, l, c = o[valid], h[valid], l[valid], c[valid]
    rng = (h - l).replace(0.0, np.nan)
    body = (c - o).abs()
    top_wick = (h - np.maximum(o, c)).clip(lower=0.0)
    bot_wick = (np.minimum(o, c) - l).clip(lower=0.0)

    wick_ratio = ((rng - body) / rng).clip(0.0, 1.0).dropna()
    up_ratio = (top_wick / rng).clip(0.0, 1.0).dropna()
    low_ratio = (bot_wick / rng).clip(0.0, 1.0).dropna()
    range_pct = ((h - l) / l * 100.0).dropna()

    return {
        "avg_wick_ratio": round(float(wick_ratio.mean()), 4) if len(wick_ratio) else 0.0,
        "upper_wick_ratio": round(float(up_ratio.mean()), 4) if len(up_ratio) else 0.0,
        "lower_wick_ratio": round(float(low_ratio.mean()), 4) if len(low_ratio) else 0.0,
        "avg_range_pct": round(float(range_pct.mean()), 4) if len(range_pct) else 0.0,
        "max_spike_pct": round(float(range_pct.max()), 4) if len(range_pct) else 0.0,
        "bars": int(len(o)),
    }


def classify_coin_behavior(
    *,
    total_trades: int,
    win_rate: float,
    quick_sl_rate: float,
    avg_wick_ratio: float,
    avg_range_pct: float,
) -> str:
    """Classify a coin's empirical trading personality."""
    if avg_range_pct >= 1.8:
        return "VOLATILE_WILD"
    if total_trades >= 3 and (quick_sl_rate >= 45.0 or (avg_wick_ratio >= 0.58 and win_rate < 45.0)):
        return "WICK_HUNTER"
    if total_trades >= 4 and win_rate < 35.0:
        return "CHOPPY_LOSER"
    if total_trades >= 3 and win_rate >= 55.0 and avg_wick_ratio < 0.58:
        return "STABLE_TRENDER"
    if avg_wick_ratio >= 0.62:
        return "WICK_HUNTER"
    if total_trades >= 3:
        return "NEUTRAL_OBSERVED"
    return "NEW_UNRATED"


def compute_h1_sr_context(h1: pd.DataFrame | None, entry: float, risk_dist: float, direction: str) -> dict:
    """Measure room from entry to nearest 24-bar H1 swing resistance (LONG) or support (SHORT)."""
    out = {
        "h1_swing_high": 0.0,
        "h1_swing_low": 0.0,
        "room_to_sr_pct": None,
        "room_to_sr_r": None,
        "ema50_dist_pct": None,
    }
    if h1 is None or len(h1) < 10 or entry <= 0 or risk_dist <= 0:
        return out
    recent = h1.tail(24)
    swing_high = float(pd.to_numeric(recent["high"], errors="coerce").max())
    swing_low = float(pd.to_numeric(recent["low"], errors="coerce").min())
    if not (math.isfinite(swing_high) and math.isfinite(swing_low)):
        return out
    out["h1_swing_high"] = swing_high
    out["h1_swing_low"] = swing_low

    d = str(direction).upper()
    room = (swing_high - entry) if d == "LONG" else (entry - swing_low)
    out["room_to_sr_pct"] = round((room / entry) * 100.0, 3)
    out["room_to_sr_r"] = round(room / risk_dist, 2)

    if len(h1) >= 50:
        c = pd.to_numeric(h1["close"], errors="coerce")
        ema50 = float(c.ewm(span=50, adjust=False, min_periods=50).mean().iloc[-1])
        if math.isfinite(ema50) and ema50 > 0:
            out["ema50_dist_pct"] = round(((entry - ema50) / ema50) * 100.0, 3)
    return out


def _compact_candles(m15: pd.DataFrame | None, bars: int = 10) -> list[dict]:
    if m15 is None or len(m15) == 0:
        return []
    out = []
    for _, row in m15.tail(bars).iterrows():
        o, h, l, c = float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])
        rng = h - l
        wick_r = round(max(0.0, (rng - abs(c - o)) / rng), 2) if rng > 1e-12 else 0.0
        out.append({
            "o": round(o, 6),
            "h": round(h, 6),
            "l": round(l, 6),
            "c": round(c, 6),
            "wr": wick_r,
        })
    return out


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    txt = str(raw_text or "").strip()
    if not txt:
        raise ValueError("Respons AI kosong")
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        txt = fenced.group(1).strip()
    else:
        start = txt.find("{")
        end = txt.rfind("}")
        if start != -1 and end != -1 and end > start:
            txt = txt[start : end + 1]
    obj = json.loads(txt)
    if not isinstance(obj, dict):
        raise ValueError("JSON AI bukan object")
    return obj


class AIGatekeeper:
    """Signal Gatekeeper & Coin Behavior Auditor powered by OpenRouter (Gemini 2.5 Flash) and/or Groq."""

    def __init__(self, secret_getter=None, session: requests.Session | None = None):
        self.secret_getter = secret_getter
        self.session = session or requests.Session()

    def _get_secret(self, name: str, default: str = "") -> str:
        val = ""
        if self.secret_getter:
            try:
                val = str(self.secret_getter(name) or "").strip()
            except Exception:
                val = ""
        if not val:
            val = str(os.getenv(name, "") or "").strip()
        return val or default

    def available_providers(self) -> dict[str, bool]:
        return {
            "OPENROUTER": bool(self._get_secret("OPENROUTER_API_KEY")),
            "GROQ": bool(self._get_secret("GROQ_API_KEY")),
        }

    def _provider_chain(self, preferred: str = "AUTO") -> list[tuple[str, str, str, str]]:
        """Return ordered list of (provider_name, url, api_key, model)."""
        or_key = self._get_secret("OPENROUTER_API_KEY")
        gr_key = self._get_secret("GROQ_API_KEY")
        or_model = self._get_secret("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL)
        gr_model = self._get_secret("GROQ_MODEL", DEFAULT_GROQ_MODEL)

        pref = str(preferred or "AUTO").upper()
        chain: list[tuple[str, str, str, str]] = []
        if pref == "GROQ":
            if gr_key:
                chain.append(("GROQ", GROQ_URL, gr_key, gr_model))
            if or_key:
                chain.append(("OPENROUTER", OPENROUTER_URL, or_key, or_model))
        else:
            if or_key:
                chain.append(("OPENROUTER", OPENROUTER_URL, or_key, or_model))
            if gr_key:
                chain.append(("GROQ", GROQ_URL, gr_key, gr_model))
        return chain

    def _call_chat_completion(
        self,
        provider: str,
        url: str,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        *,
        max_tokens: int = 240,
        json_mode: bool = True,
    ) -> str:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        if provider == "OPENROUTER":
            headers["HTTP-Referer"] = "https://coinagentx.local"
            headers["X-Title"] = "CoinAgentX Dual-Bot AI Arena"

        payload: dict[str, Any] = {
            "model": model,
            "temperature": 0.1,
            "max_tokens": int(max_tokens),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        resp = self.session.post(url, headers=headers, json=payload, timeout=(4, 10), allow_redirects=False)
        if resp.status_code != 200:
            raise RuntimeError(f"{provider} HTTP {resp.status_code}: {(resp.text or '')[:160]}")
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"{provider} mengembalikan choices kosong")
        return str((choices[0].get("message") or {}).get("content") or "").strip()

    def evaluate_signal(
        self,
        signal: dict,
        m15: pd.DataFrame | None,
        h1: pd.DataFrame | None,
        btc_trend: dict | None,
        coin_profile: dict | None,
        *,
        preferred_provider: str = "AUTO",
        min_confidence: int = 70,
        fail_mode: str = "SKIP",
    ) -> dict:
        """Evaluate a technical signal candidate using LLM + Coin Memory Profile."""
        chain = self._provider_chain(preferred_provider)
        if not chain:
            fallback = str(fail_mode or "SKIP").upper() == "FALLBACK_TECH"
            return {
                "approved": fallback,
                "decision": "ERROR_FALLBACK" if fallback else "ERROR_SKIP",
                "confidence": 0,
                "coin_trait": (coin_profile or {}).get("behavior_tag", "NEW_UNRATED"),
                "reason": "OPENROUTER_API_KEY / GROQ_API_KEY belum diisi di Streamlit Secrets atau .env.",
                "provider": "NONE",
                "model": "",
            }

        entry = float(signal.get("entry") or 0.0)
        stop = float(signal.get("stop") or 0.0)
        risk_dist = abs(entry - stop)
        sl_pct = (risk_dist / entry * 100.0) if entry > 0 else 0.0
        micro = compute_coin_microstructure(m15, lookback=24)
        sr_ctx = compute_h1_sr_context(h1, entry, risk_dist, signal.get("direction", "LONG"))

        profile_ctx = dict(coin_profile or {})
        if not profile_ctx:
            profile_ctx = {
                "behavior_tag": classify_coin_behavior(
                    total_trades=0, win_rate=0.0, quick_sl_rate=0.0,
                    avg_wick_ratio=micro["avg_wick_ratio"], avg_range_pct=micro["avg_range_pct"],
                ),
                "total_trades": 0,
                "win_rate": 0.0,
                "quick_sl_rate": 0.0,
            }

        context_json = {
            "setup": {
                "symbol": signal.get("symbol"),
                "direction": signal.get("direction"),
                "entry": round(entry, 6),
                "stop": round(stop, 6),
                "target": round(float(signal.get("target") or 0.0), 6),
                "sl_pct": round(sl_pct, 3),
                "touch_zone": signal.get("m15_touch_band"),
                "adx_m15": round(float(signal.get("adx_m15") or 0.0), 2),
                "rsi_m15_prev": round(float(signal.get("rsi_previous") or 0.0), 2),
                "rsi_m15_now": round(float(signal.get("rsi_current") or 0.0), 2),
                "m15_body_ratio": round(float(signal.get("body_ratio") or 0.0), 2),
            },
            "btc_macro": {
                "regime": (btc_trend or {}).get("regime", "UNKNOWN"),
                "btc_close_m15": round(float((btc_trend or {}).get("btc_close_m15") or 0.0), 1),
                "btc_ema20_m15": round(float((btc_trend or {}).get("btc_ema20_m15") or 0.0), 1),
            },
            "h1_structure": sr_ctx,
            "m15_microstructure_24bars": micro,
            "coin_memory_profile": {
                "behavior_tag": profile_ctx.get("behavior_tag", "NEW_UNRATED"),
                "total_trades": int(profile_ctx.get("total_trades") or 0),
                "win_rate_pct": round(float(profile_ctx.get("win_rate") or 0.0), 1),
                "quick_sl_rate_pct": round(float(profile_ctx.get("quick_sl_rate") or 0.0), 1),
                "avg_pnl_usdt": round(float(profile_ctx.get("avg_pnl_usdt") or 0.0), 2),
            },
            "last_10_m15_candles": _compact_candles(m15, bars=10),
        }

        system_prompt = (
            "Anda adalah Risk & Price-Action Gatekeeper untuk bot Crypto Perpetual Futures. "
            "Tugas Anda menyaring sinyal teknikal yang sudah lolos filter BTC Trend + H1 + M15. "
            "TOLAK (REJECT) sinyal jika: "
            "1) Ruang ke resistance/support H1 terdekat (room_to_sr_r) < 1.0R sehingga rawan mentok sebelum profit; "
            "2) Koin bertipe WICK_HUNTER atau CHOPPY_LOSER dengan histori buruk & ekor panjang beruntun pada 3 candle terakhir; "
            "3) Candle konfirmasi M15 tampak seperti jebakan kelelahan (overextended jauh dari EMA50 H1 > 4% searah entry) atau ekor berlawanan terlalu panjang; "
            "4) Struktur 10 candle M15 terakhir sangat kacau/choppy tanpa momentum bersih. "
            "SETUJUI (APPROVE) jika pullback bersih, ruang gerak >= 1.2R, dan karakter koin mendukung. "
            "Balas HANYA JSON valid dengan format persis: "
            '{"decision":"APPROVE atau REJECT","confidence":0-100,"coin_trait":"STABLE_TRENDER|WICK_HUNTER|CHOPPY_LOSER|VOLATILE_WILD|NEUTRAL","reason":"alasan singkat bahasa Indonesia maks 160 karakter"}'
        )
        user_prompt = json.dumps(context_json, ensure_ascii=False)

        last_err = ""
        for provider, url, api_key, model in chain:
            try:
                raw = self._call_chat_completion(provider, url, api_key, model, system_prompt, user_prompt)
                parsed = _extract_json_object(raw)
                dec = str(parsed.get("decision") or "REJECT").strip().upper()
                if dec not in ("APPROVE", "REJECT"):
                    dec = "REJECT"
                conf = max(0, min(100, int(round(float(parsed.get("confidence") or 0)))))
                trait = str(parsed.get("coin_trait") or profile_ctx.get("behavior_tag") or "NEUTRAL").strip().upper()[:32]
                reason = str(parsed.get("reason") or "Keputusan AI Gatekeeper").strip()[:220]
                approved = (dec == "APPROVE") and (conf >= int(min_confidence))
                if dec == "APPROVE" and conf < int(min_confidence):
                    dec = "REJECT"
                    reason = f"Skor AI {conf} < batas {int(min_confidence)} | {reason}"[:220]
                return {
                    "approved": approved,
                    "decision": dec,
                    "confidence": conf,
                    "coin_trait": trait,
                    "reason": reason,
                    "provider": provider,
                    "model": model,
                }
            except Exception as exc:
                last_err = f"{provider}: {type(exc).__name__}: {str(exc)[:120]}"
                continue

        fallback = str(fail_mode or "SKIP").upper() == "FALLBACK_TECH"
        return {
            "approved": fallback,
            "decision": "ERROR_FALLBACK" if fallback else "ERROR_SKIP",
            "confidence": 0,
            "coin_trait": str(profile_ctx.get("behavior_tag") or "NEUTRAL"),
            "reason": f"API AI gagal ({last_err})"[:220],
            "provider": "ERROR",
            "model": "",
        }

    def audit_coin_profiles(self, profiles: list[dict], preferred_provider: str = "AUTO") -> dict:
        """On-demand AI summary analyzing learned per-coin behavior profiles."""
        if not profiles:
            return {"ok": False, "report": "Belum ada data profil koin yang cukup untuk dianalisis.", "provider": "NONE"}
        chain = self._provider_chain(preferred_provider)
        if not chain:
            return {
                "ok": False,
                "report": "OPENROUTER_API_KEY atau GROQ_API_KEY belum diisi di Streamlit Secrets / .env.",
                "provider": "NONE",
            }

        compact = [
            {
                "symbol": p["symbol"],
                "tag": p["behavior_tag"],
                "trades": p["total_trades"],
                "wr_pct": round(float(p["win_rate"]), 1),
                "avg_pnl": round(float(p["avg_pnl_usdt"]), 2),
                "quick_sl": p["quick_sl_count"],
                "wick_ratio": round(float(p["avg_wick_ratio"]), 2),
                "m15_vol_pct": round(float(p["avg_range_pct"]), 2),
            }
            for p in profiles[:25]
        ]
        sys_p = (
            "Anda adalah Quant Analyst Kripto. Analisis daftar profil perilaku koin dari hasil trading bot pengguna. "
            "Buat laporan ringkas bahasa Indonesia (maksimal 180 kata) dengan 3 bagian bullet: "
            "1) Koin Paling Patuh/Mesin Profit, 2) Koin Rawan Wick/Choppy (kandidat ban 30 hari), "
            "3) Rekomendasi Praktis."
        )
        usr_p = json.dumps({"coin_profiles": compact}, ensure_ascii=False)
        last_err = ""
        for provider, url, api_key, model in chain:
            try:
                text = self._call_chat_completion(
                    provider, url, api_key, model, sys_p, usr_p, max_tokens=450, json_mode=False
                )
                return {"ok": True, "report": text, "provider": f"{provider} ({model})"}
            except Exception as exc:
                last_err = f"{provider}: {str(exc)[:120]}"
        return {"ok": False, "report": f"Gagal menghubungi API AI: {last_err}", "provider": "ERROR"}
