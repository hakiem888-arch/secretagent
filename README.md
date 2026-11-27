# CoinAgentX Dual-Bot Arena v7.1.1 (Fast & Lean)

Paper-only Futures Perpetual scanner yang membandingkan **2 bot secara head-to-head** dalam 1 aplikasi dan 1 database Supabase:
- **BOT A (`BB+RSI Murni`)**: Bollinger Bands (20, 2) M15 + RSI(14) M5 + konfirmasi 2 candle M5.
- **BOT B (`BB+RSI + EMA 9/21`)**: Seluruh aturan BOT A + filter tren EMA(9) / EMA(21) pada candle tertutup M15.
- **Trailing Stop (Opsi 1)**: Step-Based R-Multiple (`+1.0R → BE +0.05R`, `+1.5R → +0.50R`, `+2.0R → +1.20R` dst.) dengan opsi TP `2R / 3R / 4R / Open`.

## Optimasi & Pembersihan v7.1.1
- **Hapus seluruh kode & modul tidak terpakai (~95% ukuran proyek dipangkas):**
  - Menghapus folder `legacy/` (79 file v5.5 & v6.0.6), `VALIDATION.md`, `WALK_FORWARD_REPORT.md`, `futures/intrabar_stream.py`, `futures/security.py`, `futures/spot_market.py`, serta fungsi-fungsi mati di `futures/market.py`, `futures/bybit_market.py`, `futures/provider_router.py`, dan `futures/db_backend.py`.
- **Scan jauh lebih cepat (~4–10 detik untuk 50 pair):**
  - **1x query Supabase di awal scan** untuk memuat seluruh posisi aktif BOT A & BOT B (sebelumnya ~100 koneksi per scan).
  - **Pre-filter BB M15 sebelum unduh M5:** Koin yang tidak menyentuh Bollinger Band M15 dan tidak punya posisi aktif otomatis melewati pengunduhan M5 (~85% lebih sedikit request M5).
  - **Cache candle tertutup berbasis boundary bar** (M15 di-cache per 15 menit, M5 per 5 menit) pada Binance, Bybit, dan Bitget.
  - **Pengambilan candle paralel ringan (`ThreadPoolExecutor` 6 worker)** dengan HTTP connection pooling.
  - **1x koneksi DB per render dashboard** lewat `SimpleStore.dashboard_snapshot()` (sebelumnya ~18 koneksi per refresh).

## Konfigurasi Streamlit Secrets
```toml
DATABASE_URL = "postgresql://postgres.<PROJECT_REF>:<PASSWORD>@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres?sslmode=require"
TELEGRAM_BOT_TOKEN = "<BOT_TOKEN>"
TELEGRAM_CHAT_ID = "<CHAT_ID>"
```
