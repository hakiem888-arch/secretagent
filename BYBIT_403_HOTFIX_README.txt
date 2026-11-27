CoinAgentX Dual-Bot Arena v7.1.0 — Perbandingan BOT A (BB+RSI) vs BOT B (BB+RSI + EMA 9/21)

Perubahan Utama (v7.1.0):
1. Duel Head-to-Head 2 Bot dalam 1 Aplikasi & 1 Database Supabase:
   - BOT A (BB+RSI Murni): Menggunakan tabel asli `simple_signals` dan `simple_paper_trades` (100% riwayat lama tetap utuh).
   - BOT B (BB+RSI + EMA 9/21 M15): Menggunakan tabel paralel `simple_signals_b` dan `simple_paper_trades_b` dengan syarat keselarasan tren EMA 9 > EMA 21 (LONG) dan EMA 9 < EMA 21 (SHORT) pada candle tertutup M15.
   - Satu kali tarik data market per scan (tanpa menambah beban API).
   - Papan Skor Duel Head-to-Head + Kurva Ekuitas Realized + jumlah sinyal yang disaring EMA 9/21.
   - Alert Telegram bertag `[BOT A · BB+RSI Murni]` dan `[BOT B · BB+RSI + EMA 9/21]` dengan opsi filter bot di sidebar.
2. Semua fitur v7.0.6 tetap lengkap:
   - Persistensi Supabase Ganda (PostgreSQL langsung + fallback Supabase REST Sync) + auto-init schema saat Secrets berubah.
   - Step-Based R-Multiple Trailing Stop (Opsi 1) + opsi TP 2R/3R/4R/Open.
   - Rotasi endpoint resmi Bybit + proxy opsional + failover Tier 3 Bitget USDT Perpetual.
   - Tabel Hasil Analisis — Lolos Alert Telegram + filter Bot/Status/Arah/Pair & Download CSV.
