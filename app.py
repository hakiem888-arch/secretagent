"""CoinAgentX Dual-Bot Arena — BB+RSI vs BB+RSI+EMA 9/21 (Streamlit entry point)."""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from zoneinfo import ZoneInfo
import os
import time

import pandas as pd
import streamlit as st

# Read optional endpoint & proxy overrides before simple_engine imports market adapters.
for _env_key in (
    "COINAGENT_BYBIT_BASE",
    "COINAGENT_BYBIT_PROXY",
    "COINAGENT_BITGET_BASE",
    "COINAGENT_BITGET_PROXY",
    "COINAGENT_MARKET_PROXY",
):
    try:
        _val = st.secrets.get(_env_key, "")
    except Exception:
        _val = os.getenv(_env_key, "")
    if _val:
        os.environ[_env_key] = str(_val).strip()

from simple_engine import (
    APP_VERSION,
    BOT_A_ID,
    BOT_B_ID,
    BOT_LABELS,
    BOT_SHORT_LABELS,
    ScanSettings,
    SimpleTradingEngine,
    describe_trailing_state,
)

WIB = ZoneInfo("Asia/Jakarta")
UI_ENGINE_KEY = f"{APP_VERSION}-dual-bot-arena-v710"


def secret_getter(name: str):
    try:
        return st.secrets.get(name, os.getenv(name, ""))
    except Exception:
        return os.getenv(name, "")


@st.cache_resource(show_spinner=False)
def get_engine(cache_key: str):
    """Cache engine keyed by version + DB config signature so Secrets changes always re-init."""
    _ = cache_key
    return SimpleTradingEngine(secret_getter=secret_getter)


def fmt_time(ms):
    if not ms:
        return "—"
    return datetime.fromtimestamp(int(ms) / 1000, WIB).strftime("%d-%m-%Y %H:%M:%S WIB")


def fmt_pf(pf: float) -> str:
    if pf == float("inf"):
        return "∞"
    return f"{pf:.2f}"


def fmt_bot_badge(bot_id: str) -> str:
    return "🤖 BOT A · BB+RSI" if bot_id == BOT_A_ID else "⚡ BOT B · +EMA 9/21"


def load_telegram_signals(engine, limit: int = 200, bot_id: str = "ALL") -> list[dict]:
    store = engine.store
    if hasattr(store, "latest_telegram_signals"):
        try:
            return store.latest_telegram_signals(limit=limit, sent_only=False, bot_id=bot_id)
        except TypeError:
            return store.latest_telegram_signals(limit=limit, sent_only=False)
    rows = store.latest_signals(limit=max(int(limit), 1))
    enriched = []
    for s in rows:
        alert_status = str(s.get("alert_status") or "")
        is_sent = alert_status == "Alert Telegram terkirim"
        entry = float(s["entry"])
        stop = float(s["stop"])
        target = float(s["target"])
        risk_dist = abs(entry - stop)
        reward_dist = abs(target - entry) if target > 0 else 0.0
        item = dict(s)
        item.setdefault("bot_id", BOT_A_ID)
        item.update(
            sl_pct=(risk_dist / entry * 100.0) if entry > 0 else 0.0,
            tp_pct=(reward_dist / entry * 100.0) if (entry > 0 and target > 0) else 0.0,
            rr_ratio=(reward_dist / risk_dist) if (risk_dist > 0 and target > 0) else 0.0,
            delta_rsi=float(s["rsi_current"]) - float(s["rsi_previous"]),
            telegram_sent=is_sent,
        )
        enriched.append(item)
    return enriched


def build_equity_curve_df(engine, initial_equity: float) -> pd.DataFrame:
    """Build realized equity curve over time for BOT A vs BOT B."""
    trades_a = [t for t in engine.store.paper_trades(5000, bot_id=BOT_A_ID) if t["status"] != "OPEN"]
    trades_b = [t for t in engine.store.paper_trades(5000, bot_id=BOT_B_ID) if t["status"] != "OPEN"]
    if not trades_a and not trades_b:
        return pd.DataFrame()

    eq_a = float(engine.store.get_initial_equity(BOT_A_ID) or initial_equity)
    eq_b = float(engine.store.get_initial_equity(BOT_B_ID) or initial_equity)

    events = []
    for t in trades_a:
        ts = int(t.get("closed_ms") or t.get("updated_ms") or t.get("opened_ms") or 0)
        events.append((ts, BOT_A_ID, float(t.get("pnl_usdt") or 0.0)))
    for t in trades_b:
        ts = int(t.get("closed_ms") or t.get("updated_ms") or t.get("opened_ms") or 0)
        events.append((ts, BOT_B_ID, float(t.get("pnl_usdt") or 0.0)))
    events.sort(key=lambda x: x[0])

    cur_a, cur_b = eq_a, eq_b
    start_ts = events[0][0] - 60_000
    points = [{
        "Waktu": datetime.fromtimestamp(start_ts / 1000, WIB),
        "BOT A (BB+RSI)": cur_a,
        "BOT B (BB+RSI+EMA 9/21)": cur_b,
    }]
    for ts, bid, pnl in events:
        if bid == BOT_A_ID:
            cur_a += pnl
        else:
            cur_b += pnl
        points.append({
            "Waktu": datetime.fromtimestamp(ts / 1000, WIB),
            "BOT A (BB+RSI)": round(cur_a, 4),
            "BOT B (BB+RSI+EMA 9/21)": round(cur_b, 4),
        })
    return pd.DataFrame(points).set_index("Waktu")


def render_arena_scoreboard(engine, settings: ScanSettings):
    st.subheader("⚔️ Papan Skor Duel: BOT A (BB+RSI) vs BOT B (BB+RSI + EMA 9/21)")
    arena = engine.store.arena_comparison(settings.initial_equity)
    a = arena["bot_a"]
    b = arena["bot_b"]

    if arena["leader"] == "TIE":
        st.info(
            f"🤝 **Skor Sementara Seri** · Kedua bot berada di ekuitas yang sama "
            f"(Total sinyal: BOT A = {a['signals_count']} | BOT B = {b['signals_count']} · "
            f"Disaring EMA 9/21 = {arena['filtered_by_ema']} sinyal)."
        )
    else:
        win_label = BOT_LABELS[arena["leader"]]
        st.success(
            f"🏆 **Pemimpin Sementara: {win_label}** · Unggul **+{arena['lead_usdt']:,.2f} USDT "
            f"(+{arena['lead_pct']:.2f}%)** · EMA 9/21 menyaring **{arena['filtered_by_ema']}** sinyal lawan tren."
        )

    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown("#### 🤖 BOT A · BB(20, 2) + RSI(14) Murni")
        a1, a2, a3 = st.columns(3)
        a1.metric("Ekuitas BOT A", f"{a['equity']:,.2f} USDT", f"{a['total_pnl']:+,.2f} ({a['roi_pct']:+.2f}%)")
        a2.metric("Win Rate", f"{a['win_rate']:.1f}%", f"{a['wins']}W / {a['losses']}L")
        a3.metric("Aktif / Selesai", f"{a['active']} / {a['closed']}", f"PF {fmt_pf(a['profit_factor'])}")

    with col_b:
        st.markdown("#### ⚡ BOT B · BB(20, 2) + RSI(14) + EMA 9/21 M15")
        b1, b2, b3 = st.columns(3)
        b1.metric("Ekuitas BOT B", f"{b['equity']:,.2f} USDT", f"{b['total_pnl']:+,.2f} ({b['roi_pct']:+.2f}%)")
        b2.metric("Win Rate", f"{b['win_rate']:.1f}%", f"{b['wins']}W / {b['losses']}L")
        b3.metric("Aktif / Selesai", f"{b['active']} / {b['closed']}", f"PF {fmt_pf(b['profit_factor'])}")

    comp_rows = [
        {"Metrik": "Strategi", "BOT A (BB+RSI Murni)": "BB(20,2) M15 + RSI(14) M5", "BOT B (BB+RSI + EMA 9/21)": "BB(20,2) M15 + RSI(14) M5 + EMA 9/21 M15"},
        {"Metrik": "Modal Awal (USDT)", "BOT A (BB+RSI Murni)": f"{a['initial_equity']:,.2f}", "BOT B (BB+RSI + EMA 9/21)": f"{b['initial_equity']:,.2f}"},
        {"Metrik": "Ekuitas Saat Ini (USDT)", "BOT A (BB+RSI Murni)": f"{a['equity']:,.2f}", "BOT B (BB+RSI + EMA 9/21)": f"{b['equity']:,.2f}"},
        {"Metrik": "Total PnL (USDT / %)", "BOT A (BB+RSI Murni)": f"{a['total_pnl']:+,.2f} ({a['roi_pct']:+.2f}%)", "BOT B (BB+RSI + EMA 9/21)": f"{b['total_pnl']:+,.2f} ({b['roi_pct']:+.2f}%)"},
        {"Metrik": "Realized / Unrealized (USDT)", "BOT A (BB+RSI Murni)": f"{a['realized']:+,.2f} / {a['unrealized']:+,.2f}", "BOT B (BB+RSI + EMA 9/21)": f"{b['realized']:+,.2f} / {b['unrealized']:+,.2f}"},
        {"Metrik": "Total Sinyal Lolos", "BOT A (BB+RSI Murni)": str(a["signals_count"]), "BOT B (BB+RSI + EMA 9/21)": f"{b['signals_count']} (filter -{arena['filtered_by_ema']})"},
        {"Metrik": "Posisi Aktif / Trade Selesai", "BOT A (BB+RSI Murni)": f"{a['active']} / {a['closed']}", "BOT B (BB+RSI + EMA 9/21)": f"{b['active']} / {b['closed']}"},
        {"Metrik": "Win / Loss / BE", "BOT A (BB+RSI Murni)": f"{a['wins']} / {a['losses']} / {a['breakevens']}", "BOT B (BB+RSI + EMA 9/21)": f"{b['wins']} / {b['losses']} / {b['breakevens']}"},
        {"Metrik": "Win Rate (%)", "BOT A (BB+RSI Murni)": f"{a['win_rate']:.1f}%", "BOT B (BB+RSI + EMA 9/21)": f"{b['win_rate']:.1f}%"},
        {"Metrik": "Profit Factor", "BOT A (BB+RSI Murni)": fmt_pf(a["profit_factor"]), "BOT B (BB+RSI + EMA 9/21)": fmt_pf(b["profit_factor"])},
        {"Metrik": "Max Drawdown Realized (%)", "BOT A (BB+RSI Murni)": f"{a['max_drawdown_pct']:.2f}%", "BOT B (BB+RSI + EMA 9/21)": f"{b['max_drawdown_pct']:.2f}%"},
    ]
    st.dataframe(pd.DataFrame(comp_rows), use_container_width=True, hide_index=True)

    curve_df = build_equity_curve_df(engine, settings.initial_equity)
    if not curve_df.empty:
        st.caption("Kurva Ekuitas Realized (BOT A vs BOT B)")
        st.line_chart(curve_df)


def render_telegram_analysis_table(engine):
    st.subheader("Tabel Hasil Analisis — Lolos Alert Telegram")

    all_passed = load_telegram_signals(engine, limit=250, bot_id="ALL")
    sent_only_list = [s for s in all_passed if s["telegram_sent"]]
    cnt_a = sum(1 for s in all_passed if s.get("bot_id", BOT_A_ID) == BOT_A_ID)
    cnt_b = sum(1 for s in all_passed if s.get("bot_id") == BOT_B_ID)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total Sinyal Lolos", len(all_passed))
    m2.metric("Terkirim ke Telegram", len(sent_only_list))
    m3.metric("Sinyal BOT A (BB+RSI)", cnt_a)
    m4.metric("Sinyal BOT B (+EMA 9/21)", cnt_b)

    f1, f2, f3, f4 = st.columns([1.2, 1.2, 0.9, 1.1])
    bot_filter = f1.selectbox("Filter Bot", ["Semua Bot", BOT_SHORT_LABELS[BOT_A_ID], BOT_SHORT_LABELS[BOT_B_ID]], index=0)
    only_sent = f2.toggle("Hanya berstatus 'Terkirim'", value=False)
    dir_filter = f3.selectbox("Filter Arah", ["Semua", "LONG", "SHORT"], index=0)
    pair_query = f4.text_input("Cari Pair", placeholder="Contoh: BTCUSDT").strip().upper()

    filtered = []
    for s in all_passed:
        bid = s.get("bot_id", BOT_A_ID)
        if bot_filter == BOT_SHORT_LABELS[BOT_A_ID] and bid != BOT_A_ID:
            continue
        if bot_filter == BOT_SHORT_LABELS[BOT_B_ID] and bid != BOT_B_ID:
            continue
        if only_sent and not s["telegram_sent"]:
            continue
        if dir_filter != "Semua" and s["direction"] != dir_filter:
            continue
        if pair_query and pair_query not in str(s["symbol"]).upper():
            continue
        filtered.append(s)

    if not filtered:
        st.info("Belum ada data analisis yang cocok dengan filter alert Telegram.")
        return

    rows = []
    for s in filtered:
        target_val = float(s["target"])
        bid = s.get("bot_id", BOT_A_ID)
        rows.append({
            "Waktu Alert (WIB)": fmt_time(s["created_ms"]),
            "Bot": fmt_bot_badge(bid),
            "Pair": s["symbol"],
            "Arah": "🟢 BUY / LONG" if s["direction"] == "LONG" else "🔴 SELL / SHORT",
            "Setup BB M15": f"Touch {s['touch_band']}",
            "RSI(14) M5": f"{s['rsi_previous']:.2f} → {s['rsi_current']:.2f}",
            "Delta RSI": f"{s['delta_rsi']:+.2f}",
            "Entry": round(float(s["entry"]), 6),
            "SL Awal": round(float(s["stop"]), 6),
            "Take Profit": round(target_val, 6) if target_val > 0 else "Open (Trail)",
            "Risiko SL (%)": round(float(s["sl_pct"]), 3),
            "Target TP (%)": round(float(s["tp_pct"]), 3) if target_val > 0 else "Trailing",
            "R:R": f"1 : {s['rr_ratio']:.2f}" if target_val > 0 else "Trailing",
            "Candle M5 (WIB)": fmt_time(s["m5_close_ms"]),
            "Sumber Market": s["provider"],
            "Status Paper": s["paper_status"],
            "Status Alert Tele": "✅ Terkirim" if s["telegram_sent"] else s["alert_status"],
        })

    df_tele = pd.DataFrame(rows)
    st.dataframe(df_tele, use_container_width=True, hide_index=True)

    st.download_button(
        label="Download Tabel Analisis (CSV)",
        data=df_tele.to_csv(index=False).encode("utf-8"),
        file_name=f"coinagentx_arena_alert_telegram_{datetime.now(WIB).strftime('%Y%m%d_%H%M')}.csv",
        mime="text/csv",
    )


def render_dashboard(engine, settings: ScanSettings, auto_scan: bool):
    st.title("CoinAgentX · Dual-Bot Reversal Arena")
    trail_badge = "Step R-Multiple Trailing ON" if settings.trailing_stop_enabled else "Fixed SL"
    tp_badge = f"TP {settings.tp_multiple:g}R" if settings.tp_multiple > 0 else "TP Open (Trailing)"
    mode_badge = "Duel BOT A vs BOT B" if settings.dual_bot_enabled else "Mode Tunggal BOT A"
    st.caption(f"Versi {APP_VERSION} · {mode_badge} · Futures Perpetual · {trail_badge} · {tp_badge} · Paper Only")
    st.warning("Mode simulasi saja. Aplikasi tidak mengirim order ke Binance, Bybit, atau Bitget.")

    if not getattr(engine.store, "is_persistent_cloud", bool(engine.store.pg_url)):
        st.error(
            "⚠️ Penyimpanan masih memakai SQLite lokal (sementara). Catatan paper trading akan hilang saat "
            "update/reboot Streamlit Cloud. Isi `DATABASE_URL` (Supabase Transaction Pooler) atau "
            "`SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` di Streamlit Secrets."
        )
    elif getattr(engine.store, "restored_from_supabase", False):
        st.info(f"☁️ {engine.store.last_supabase_sync_note}")

    manual_scan = st.button("Scan sekarang (BOT A & BOT B)", type="primary", use_container_width=False)
    last_run = engine.store.latest_run()
    last_tick = float(st.session_state.get("simple_last_scan_monotonic", 0.0))
    due = auto_scan and (not last_run or (time.monotonic() - last_tick >= settings.interval_seconds - 1))

    if manual_scan or due:
        with st.spinner("Memindai market Futures untuk BOT A (BB+RSI) & BOT B (BB+RSI+EMA 9/21)…"):
            report = engine.scan(settings, force=manual_scan)
        st.session_state["simple_last_scan_monotonic"] = time.monotonic()
        st.session_state["simple_last_report"] = report
        if report.get("status") == "FAILED":
            st.error(report.get("error", "Scan gagal"))
        elif report.get("status") == "BUSY":
            st.info(report.get("note", "Scanner sedang berjalan."))
        else:
            cnt_a = len(report.get("signals_bot_a") or [])
            cnt_b = len(report.get("signals_bot_b") or [])
            st.success(
                f"Scan selesai · {report.get('scanned', 0)} pair diperiksa · "
                f"Sinyal baru: BOT A = {cnt_a} | BOT B = {cnt_b}."
            )

    report = st.session_state.get("simple_last_report") or {}
    last_run = engine.store.latest_run() or {}
    provider = report.get("provider") or last_run.get("provider") or "Belum terhubung"
    kind = report.get("instrument_kind") or last_run.get("instrument_kind") or "—"
    storage_short = "Supabase PostgreSQL" if engine.store.pg_url else ("Supabase REST" if engine.store.is_persistent_cloud else "SQLite Lokal")

    c1, c2, c3 = st.columns(3)
    c1.metric("Sumber market", provider)
    c2.metric("Instrumen", kind.replace("_", " "))
    c3.metric("Database", storage_short)

    render_arena_scoreboard(engine, settings)

    st.divider()
    render_telegram_analysis_table(engine)

    st.divider()
    st.subheader("Paper trading aktif (Step R-Multiple Trailing Stop)")
    active_all = engine.store.active_trades(bot_id="ALL")
    active_filter = st.radio(
        "Tampilkan posisi aktif:",
        ["Semua Bot", BOT_SHORT_LABELS[BOT_A_ID], BOT_SHORT_LABELS[BOT_B_ID]],
        horizontal=True,
        key="active_bot_filter",
    )
    active_filtered = [
        t for t in active_all
        if active_filter == "Semua Bot"
        or (active_filter == BOT_SHORT_LABELS[BOT_A_ID] and t.get("bot_id", BOT_A_ID) == BOT_A_ID)
        or (active_filter == BOT_SHORT_LABELS[BOT_B_ID] and t.get("bot_id") == BOT_B_ID)
    ]
    if active_filtered:
        active_rows = []
        for t in active_filtered:
            tstate = describe_trailing_state(t)
            upnl = (t["mark_price"] - t["entry"]) * t["quantity"] * (1 if t["direction"] == "LONG" else -1)
            active_rows.append({
                "Bot": fmt_bot_badge(t.get("bot_id", BOT_A_ID)),
                "Pair": t["symbol"],
                "Arah": "🟢 LONG" if t["direction"] == "LONG" else "🔴 SHORT",
                "Entry": round(float(t["entry"]), 6),
                "SL Awal": round(float(tstate["initial_stop"]), 6),
                "SL Aktif (Trail)": round(float(t["stop"]), 6),
                "Status Trailing": tstate["trail_stage"],
                "TP": round(float(t["target"]), 6) if float(t["target"] or 0) > 0 else "Open (Trail)",
                "Mark": round(float(t["mark_price"]), 6),
                "Profit (R)": f"{tstate['current_r']:+.2f}R",
                "Leverage": f"{t['leverage']}x",
                "Unrealized PnL (USDT)": round(upnl, 4),
            })
        st.dataframe(pd.DataFrame(active_rows), use_container_width=True, hide_index=True)
    else:
        st.caption("Tidak ada posisi paper yang sedang terbuka untuk filter ini.")

    with st.expander("Riwayat paper trading (BOT A & BOT B)"):
        all_trades = engine.store.paper_trades(200, bot_id="ALL")
        closed = [t for t in all_trades if t["status"] != "OPEN"]
        hist_filter = st.radio(
            "Filter riwayat:",
            ["Semua Bot", BOT_SHORT_LABELS[BOT_A_ID], BOT_SHORT_LABELS[BOT_B_ID]],
            horizontal=True,
            key="history_bot_filter",
        )
        closed_filtered = [
            t for t in closed
            if hist_filter == "Semua Bot"
            or (hist_filter == BOT_SHORT_LABELS[BOT_A_ID] and t.get("bot_id", BOT_A_ID) == BOT_A_ID)
            or (hist_filter == BOT_SHORT_LABELS[BOT_B_ID] and t.get("bot_id") == BOT_B_ID)
        ]
        if closed_filtered:
            df_closed = pd.DataFrame([{
                "Bot": fmt_bot_badge(t.get("bot_id", BOT_A_ID)),
                "Pair": t["symbol"],
                "Arah": t["direction"],
                "Entry": round(float(t["entry"]), 6),
                "SL Terakhir": round(float(t["stop"]), 6),
                "Exit": round(float(t["exit_price"]), 6) if t["exit_price"] is not None else "—",
                "Status": t["status"],
                "PnL (USDT)": round(float(t["pnl_usdt"]), 4),
                "Waktu buka": fmt_time(t["opened_ms"]),
                "Waktu tutup": fmt_time(t["closed_ms"]),
            } for t in closed_filtered])
            st.dataframe(df_closed, use_container_width=True, hide_index=True)
            st.download_button(
                label="Download Riwayat Trade (CSV)",
                data=df_closed.to_csv(index=False).encode("utf-8"),
                file_name=f"coinagentx_arena_trades_{datetime.now(WIB).strftime('%Y%m%d_%H%M')}.csv",
                mime="text/csv",
            )
        else:
            st.caption("Belum ada posisi yang ditutup.")

    with st.expander("Status scanner & diagnosa provider"):
        st.write({
            "Status scan terakhir": last_run.get("status", "Belum ada scan"),
            "Waktu scan terakhir": fmt_time(last_run.get("at_ms")),
            "Pair diperiksa": last_run.get("scanned", 0),
            "Total sinyal baru (A+B)": last_run.get("signals", 0),
            "Pair gagal dibaca": last_run.get("failed", 0),
            "Catatan": last_run.get("note", ""),
            "Failover aktif": getattr(engine.market, "failover_reason", None) or "Tidak ada",
            "Mode Arena": "BOT A vs BOT B Aktif" if settings.dual_bot_enabled else "Hanya BOT A",
            "Trailing Stop": "Step R-Multiple (Aktif)" if settings.trailing_stop_enabled else "Nonaktif",
            "Target TP": f"{settings.tp_multiple:g}R" if settings.tp_multiple > 0 else "Open (Trailing Only)",
            "Telegram": "Terkonfigurasi" if engine.telegram_configured else "Belum dikonfigurasi",
            "Database": getattr(engine.store, "storage_label", "PostgreSQL" if engine.store.pg_url else "SQLite"),
            "Sinkronisasi Supabase": getattr(engine.store, "last_supabase_sync_note", "") or ("Aktif (PostgreSQL langsung)" if engine.store.pg_url else "—"),
        })
        b1, b2 = st.columns(2)
        check_prov = b1.button("Cek koneksi provider (Binance / Bybit / Bitget)")
        check_db = b2.button("Cek koneksi & simpan Supabase")
        if check_db:
            if hasattr(engine.store, "verify_persistence_health"):
                db_health = engine.store.verify_persistence_health()
                if db_health.get("ok"):
                    st.success(f"✅ {db_health['label']} — {db_health['detail']}")
                else:
                    st.error(f"❌ {db_health['label']} — {db_health['detail']}")
        if check_prov:
            diag = engine.market.verify_futures_providers()
            diag_rows = []
            for tier_key in ("primary", "fallback", "tertiary"):
                if tier_key in diag:
                    d = diag[tier_key]
                    diag_rows.append({
                        "Tier": tier_key.upper(),
                        "Provider": d["provider"],
                        "Instrumen": d["instrument_kind"],
                        "Status": "✅ OK" if d["ok"] else "❌ Gagal",
                        "HTTP": d["http_status"] or "—",
                        "Kelas Error": d["error_class"] or "—",
                        "Detail": d["error_detail"] or "Normal",
                    })
            st.dataframe(pd.DataFrame(diag_rows), use_container_width=True, hide_index=True)
        if report.get("errors"):
            st.write("Kesalahan pair terakhir:")
            for error in report["errors"][:8]:
                st.caption(error)

    with st.expander("Logika strategi Duel BOT A vs BOT B & Trailing Stop"):
        st.markdown(
            "**🤖 BOT A — BB(20, 2) + RSI(14) Murni (Baseline):**\n"
            "- **LONG:** candle tertutup M15 menyentuh Bollinger bawah; candle tertutup M5 berikutnya bullish "
            "dengan high & close lebih tinggi dari candle sebelumnya; RSI(14) M5 sebelumnya ≤ 30 dan naik.\n"
            "- **SHORT:** candle tertutup M15 menyentuh Bollinger atas; candle tertutup M5 berikutnya bearish "
            "dengan low & close lebih rendah dari candle sebelumnya; RSI(14) M5 sebelumnya ≥ 70 dan turun.\n\n"
            "**⚡ BOT B — BB(20, 2) + RSI(14) + Filter Tren EMA 9/21 M15:**\n"
            "- Memakai **seluruh syarat BOT A**, ditambah syarat keselarasan tren **EMA(9) / EMA(21) pada candle tertutup M15**:\n"
            "  - **LONG** hanya diambil jika **EMA 9 > EMA 21** (beli *pullback/dip* searah tren naik).\n"
            "  - **SHORT** hanya diambil jika **EMA 9 < EMA 21** (jual *rally* searah tren turun).\n\n"
            "**🛡️ Step R-Multiple Trailing Stop (Opsi 1 — Sama untuk Kedua Bot):**\n"
            "- Profit ≥ **+1.0R** → SL digeser ke **Break-Even (+0.05R)**.\n"
            "- Profit ≥ **+1.5R** → SL mengunci **+0.50R**.\n"
            "- Jika TP > 2R / Open: Profit ≥ **+2.0R** → SL mengunci **+1.20R**, lalu naik **+0.50R** tiap kenaikan **+0.50R**."
        )


def main():
    st.set_page_config(page_title="CoinAgentX Dual-Bot Arena", page_icon="⚔️", layout="wide")
    st.markdown(
        "<style>.block-container{max-width:1380px;padding-top:1.3rem}"
        "[data-testid=stMetric]{border:1px solid rgba(128,128,128,.25);border-radius:10px;padding:10px}</style>",
        unsafe_allow_html=True,
    )
    db_sig_src = "|".join(
        str(secret_getter(k) or "")
        for k in ("DATABASE_URL", "SUPABASE_DB_URL", "POSTGRES_URL", "COINAGENT_DATABASE_URL", "SUPABASE_URL")
    )
    db_sig = sha256(db_sig_src.encode("utf-8")).hexdigest()[:12]
    engine = get_engine(f"{UI_ENGINE_KEY}:{db_sig}")

    st.sidebar.title("Pengaturan Arena")
    dual_bot_enabled = st.sidebar.toggle("Aktifkan Duel BOT A vs BOT B", value=True)
    auto_scan = st.sidebar.toggle("Auto scan", value=True)
    scan_interval = st.sidebar.selectbox("Interval scan", [60, 120, 300], index=0,
                                         format_func=lambda x: f"{x // 60} menit" if x >= 60 else f"{x} detik")
    symbols = st.sidebar.select_slider("Jumlah pair", options=[10, 20, 30, 50, 75, 100], value=50)
    saved_equity = engine.store.get_initial_equity(BOT_A_ID)
    initial_equity = st.sidebar.number_input("Modal awal per bot (USDT)", min_value=50.0, max_value=1_000_000.0,
                                              value=float(saved_equity or 1000.0), step=50.0, disabled=saved_equity is not None)
    if saved_equity is not None:
        st.sidebar.caption("Modal awal sudah tersimpan di database agar duel BOT A vs BOT B adil.")
    risk_pct = st.sidebar.slider("Risiko paper per posisi (%)", min_value=0.1, max_value=2.0, value=0.5, step=0.1)
    leverage = st.sidebar.selectbox("Leverage simulasi", [1, 2, 3, 5, 10, 20], index=1)

    st.sidebar.divider()
    st.sidebar.markdown("**Trailing Stop (Opsi 1)**")
    trailing_enabled = st.sidebar.toggle("Step R-Multiple Trailing Stop", value=True)
    tp_options = {
        "2R (Standar)": 2.0,
        "3R (Diperluas)": 3.0,
        "4R (Trend)": 4.0,
        "Open (Trailing Only)": 0.0,
    }
    tp_label = st.sidebar.selectbox("Target Take Profit", list(tp_options.keys()), index=0)
    tp_multiple = tp_options[tp_label]
    if not trailing_enabled and tp_multiple == 0.0:
        st.sidebar.warning("Mode Open memerlukan Trailing Stop aktif; otomatis menggunakan TP 2R.")
        tp_multiple = 2.0

    st.sidebar.divider()
    send_telegram = st.sidebar.toggle("Kirim alert Telegram", value=True)
    tele_scope_map = {
        "Kedua Bot (A & B)": "BOTH",
        "Hanya BOT A (BB+RSI)": BOT_A_ID,
        "Hanya BOT B (+EMA 9/21)": BOT_B_ID,
    }
    tele_scope_label = st.sidebar.selectbox("Cakupan Alert Telegram", list(tele_scope_map.keys()), index=0, disabled=not send_telegram)
    st.sidebar.caption("Token bot, Chat ID, dan Supabase Secrets diatur di Streamlit Secrets.")

    settings = ScanSettings(
        symbols=int(symbols),
        interval_seconds=int(scan_interval),
        initial_equity=float(initial_equity),
        risk_pct=float(risk_pct),
        leverage=int(leverage),
        send_telegram=bool(send_telegram),
        trailing_stop_enabled=bool(trailing_enabled),
        tp_multiple=float(tp_multiple),
        dual_bot_enabled=bool(dual_bot_enabled),
        telegram_bot_scope=tele_scope_map[tele_scope_label],
    )
    fragment = st.fragment(run_every=f"{scan_interval}s" if auto_scan else None)
    fragment(render_dashboard)(engine, settings, auto_scan)


if __name__ == "__main__":
    main()
