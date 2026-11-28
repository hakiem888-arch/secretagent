# CoinAgentX Dual-Bot Arena v7.1.2 (BB+RSI vs BB+RSI+ADX + Perpetual Sizing + SL Guardrails)

Paper-only Futures Perpetual scanner yang membandingkan **2 bot secara head-to-head** dalam 1 aplikasi & 1 database Supabase:
- **BOT A (`BB+RSI Murni`)**: Bollinger Bands (20, 2) M15 + RSI(14) M5 + konfirmasi 2 candle M5.
- **BOT B (`BB+RSI + ADX<30`, Opsi 1)**: Seluruh aturan BOT A + filter anti-tren-ekstrem **Wilder ADX(14) M15 < 30** (dapat diubah 25/30/35 di sidebar).
- **Ukuran Posisi Perpetual Asli (`Margin × Leverage`):** Mode `% dari Modal`, `Nominal USD`, atau `Risiko Tetap` (1x–50x) dengan proteksi likuidasi terisolasi (`CLOSED_LIQ`) dan kolom `Margin`, `Nilai Posisi`, serta `ROE (%)`.
- **Memori SL (Level 1 + Level 2) Independen per Bot:**
  - Level 1: Cooldown pasca-1x SL (30–180 menit, default 60 menit).
  - Level 2: Auto-Mute pasca-2x/3x SL beruntun dalam 7 hari (12–48 jam, default 24 jam). Reset otomatis ke 0 saat cetak 1x Win/BE.
- **Step-Based R-Multiple Trailing Stop (Opsi 1):** `+1.0R → BE (+0.05R)`, `+1.5R → +0.50R`, `+2.0R → +1.20R` dst. dengan opsi TP `2R / 3R / 4R / Open`.
- **Cepat & Ringan (23 file):** Fetch paralel 6 worker, pre-filter BB M15, cache candle per bar, 1x koneksi DB per scan & per refresh dashboard, persistensi Supabase PostgreSQL & REST Sync + auto-migrasi kolom, serta failover 3-tier Binance → Bybit → Bitget.
