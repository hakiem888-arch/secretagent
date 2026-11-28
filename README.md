# CoinAgentX Dual-Bot Arena v7.1.3 (SL% Filter 0.25%–2% + Auto-Leverage Anti-Likuidasi)

Paper-only Futures Perpetual scanner yang membandingkan **2 bot secara head-to-head** dalam 1 aplikasi & 1 database Supabase:
- **BOT A (`BB+RSI Murni`)**: Bollinger Bands (20, 2) M15 + RSI(14) M5 + konfirmasi 2 candle M5.
- **BOT B (`BB+RSI + ADX<30`, Opsi 1)**: Seluruh aturan BOT A + filter anti-tren-ekstrem **Wilder ADX(14) M15 < 30** (25/30/35 di sidebar).
- **Filter Rentang SL% Sehat + Auto-Leverage Anti-Likuidasi (v7.1.3):**
  - Default **Min SL = `0.25%`** (menolak SL terlalu mepet yang rawan tersapu wick M5) & **Max SL = `2.0%`** (menolak SL candle ekstrem).
  - **Auto-Leverage:** Jika SL lebar, leverage efektif otomatis diturunkan agar kerugian SL tidak melewati batas ROE margin (default `≤ 30%`, maks keras `65%` — posisi secara matematis mustahil terkena likuidasi terisolasi sebelum SL).
  - Format presisi harga pintar untuk koin murah seperti `PEPEUSDT` (hingga 8 desimal).
- **Ukuran Posisi Perpetual Asli (`Margin × Leverage`):** Mode `% dari Modal`, `Nominal USD`, atau `Risiko Tetap` (1x–50x).
- **Memori SL (Level 1 + Level 2) Independen per Bot:** Cooldown pasca-1x SL (default 60 menit) & Auto-Mute pasca-2x SL beruntun (default 24 jam).
- **Step-Based R-Multiple Trailing Stop (Opsi 1):** `+1.0R → BE (+0.05R)`, `+1.5R → +0.50R`, `+2.0R → +1.20R` dst. dengan opsi TP `2R / 3R / 4R / Open`.
