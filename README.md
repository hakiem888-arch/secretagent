# CoinAgentX · Dual-Bot AI Arena (`v7.2.0-ai-arena`)

Versi Versus Paper-Trading dengan **AI Signal Gatekeeper** dan **Coin Memory Profiler** untuk menguji langsung duel **ADX(14) vs AI** secara objektif (default **Mode 2**).

## Mode Duel Bawaan (Mode 2: `ADX_VS_AI`)
- **🤖 BOT A (Kontrol Teknikal):** Tren BTC (H1+M15) + Struktur Pair H1 (`EMA 50`) + Pullback & Konfirmasi M15 + **ADX(14) M15 < 30** + Filter SL `0.25%–2.0%` + Auto-Leverage + Anti-Gorengan 30 Hari.
- **🧠 BOT B (Penantang AI):** Tren BTC (H1+M15) + Struktur Pair H1 (`EMA 50`) + Pullback & Konfirmasi M15 + **AI Signal Gatekeeper & Memori Sifat Koin** *(ADX diganti AI)*.
- Mode 1 (`ADX vs ADX+AI`) dan Mode 3 (`M15 vs M15+AI`) tetap bisa dipilih sewaktu-waktu dari sidebar.

## Konfigurasi Streamlit Secrets
Tambahkan salah satu atau kedua API key AI berikut di **Streamlit Cloud → Settings → Secrets** (selain Telegram & Supabase):

```toml
OPENROUTER_API_KEY = "sk-or-v1-..."
OPENROUTER_MODEL = "google/gemini-2.5-flash"

# Opsional sebagai cadangan otomatis (auto-failover):
GROQ_API_KEY = "gsk_..."
GROQ_MODEL = "llama-3.3-70b-versatile"
```

## Cara Update & Reset Bersih
1. Ekstrak ZIP ini, timpa seluruh file di repositori GitHub Versus Anda, lalu commit & push.
2. Tambahkan `OPENROUTER_API_KEY` dan/atau `GROQ_API_KEY` ke Streamlit Secrets.
3. Klik **Manage app → ⋮ → Reboot app**. Tabel baru `simple_coin_profiles` dan `simple_ai_decisions` otomatis dibuat di Supabase.
