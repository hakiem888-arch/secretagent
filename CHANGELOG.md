## v7.2.0-ai-arena
- Default **Mode 2 (`ADX_VS_AI`)**: BOT A (Teknikal + ADX<30) vs BOT B (Teknikal + AI Gatekeeper & Memori Sifat Koin).
- Menambahkan **Coin Memory Profiler** (`simple_coin_profiles`, 0 token API): merekam rasio *wick*, volatilitas M15, *Quick-SL ≤30m*, dan klasifikasi sifat koin (`STABLE_TRENDER`, `WICK_HUNTER`, `CHOPPY_LOSER`, `VOLATILE_WILD`).
- Menambahkan **AI Signal Gatekeeper** (`futures/ai_gatekeeper.py`) mendukung OpenRouter (`google/gemini-2.5-flash`) & Groq (`llama-3.3-70b-versatile`) dengan *auto-failover*, *dedup* keputusan di DB (`simple_ai_decisions`), dan tombol *on-demand* Analisis Sifat Koin.

# Changelog

## 7.0.0-simple

- Replaced the active Hybrid Adaptive strategy path with one deterministic reversal engine.
- Entry rules now use only M15 Bollinger Bands (20, 2), M5 RSI (14), and M5 candle reversal confirmation.
- Simplified the Streamlit dashboard to signals, paper positions, history, and a small settings panel.
- Replaced the old worker arguments and deploy service with the lightweight paper-only scanner.
- Kept the previous v6.0.6 source under `legacy/hybrid_v606/` as reference; it is not loaded by the active app.

## v7.0.1 — Bybit endpoint and 403 diagnostics
- Removed outdated/incorrect regional fallback hosts; retained official Indonesia and global mainnet endpoints.
- Generic HTTP 403 is classified as UNKNOWN_403 unless the response explicitly indicates regional restriction or returns HTTP 451.
- Added per-host status summary when all official endpoints fail.
- Added Streamlit Secrets override for `COINAGENT_BYBIT_BASE` and updated market-access probe to use the app's fallback behavior.
