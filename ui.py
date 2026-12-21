from __future__ import annotations

import hashlib
import html
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from time import monotonic

import numpy as np
import pandas as pd
import streamlit as st

from access import IDLE_SECONDS, configured_roles, login
from analytics import (
    SORT_OPTIONS,
    build_agenda,
    months_between,
    position_variants,
    search_employees,
    similar_employees,
    sort_frame,
    tenure_text,
)
from charts import (
    chart_activity,
    chart_departments,
    chart_heatmap,
    chart_hiring,
    chart_positions,
    chart_tenure,
)
from dashboard import Snapshot
from db import Store
from exchange import (
    STATE_LABEL,
    department_summary,
    excel_bytes,
    export_frame,
    plan_import,
    plan_report,
    read_upload,
    safe_export,
    template_bytes,
)
from validation import (
    APP_NAME,
    COMPANY,
    CONTRACTS,
    DEPT_COLOR,
    FIELD_LABEL,
    MIN_DATE,
    POSITION_CATALOG,
    PROBATION_DAYS,
    STATUSES,
    _s,
    clean_record,
    fmt_date,
    norm_text,
    num,
    parse_date,
    today_wib,
)


def store() -> Store:
    return st.session_state["_store"]


def snap() -> Snapshot:
    return st.session_state["_snapshot"]


def departments():
    return list(snap().master)


def plain(value):
    # Entitas angka melindungi tanda Markdown serta tautan otomatis.
    return "".join(ch if ch.isalnum() or ch == " " else f"&#{ord(ch)};" for ch in str(value))


def fault(error):
    st.error("Tindakan gagal. Periksa keterangan berikut.")
    st.text(str(error))


def suggest_employee_id(dept):
    code = snap().master[dept]

    def compute():
        ids = snap().raw.employee_id
        matches = ids.str.extract(rf"^{re.escape(code)}-(\d+)$", flags=re.I, expand=False).dropna()
        return f"{code}-{max(map(int, matches), default=0) + 1:03d}"

    return snap().get(("id", dept), compute)


def versions(frame):
    return dict(zip(frame.employee_id, frame.version))


def new_snapshot():
    st.session_state.pop("_snapshot", None)
    bump()


def pending_name(name):
    # Pada rerun pertama hanya jadwalkan pemrosesan. Hentikan timer segera setelah stabil.
    token = (snap().key, name_key_for_timer(name))
    if st.session_state.get("_lookup") != token:
        st.session_state.update(_lookup=token, _ready_at=monotonic() + 0.35)
    if not name or monotonic() >= st.session_state["_ready_at"]:
        return False

    @st.fragment(run_every=0.15)
    def wait_name():
        if monotonic() >= st.session_state["_ready_at"]:
            st.rerun()
        st.caption("Memeriksa nama…")

    wait_name()
    return True


def name_key_for_timer(name):
    return name.strip().casefold()


ST_VER = tuple(int(x) for x in re.findall(r"\d+", st.__version__)[:2])
# Streamlit baru memakai width="stretch"; versi lama memakai use_container_width.
STRETCH = (
    {"width": "stretch"} if '"stretch"' in (st.dataframe.__doc__ or "") else {"use_container_width": True}
)
SELECT_OK = ST_VER >= (1, 35)  # st.dataframe(on_select=...)
ICON_LABELS = ST_VER >= (1, 40)  # ikon :material/...: pada label widget
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

CSS = "<style>" + Path(__file__).with_name("style.css").read_text(encoding="utf-8") + "</style>"

NAV = {  # kunci: (judul, ikon material, emoji cadangan)
    "dashboard": ("Dashboard", "dashboard", "📊"),
    "directory": ("Direktori Karyawan", "groups", "👥"),
    "add": ("Tambah Karyawan", "person_add", "➕"),
    "analytics": ("Analitik HR", "monitoring", "📈"),
    "io": ("Impor dan Ekspor", "import_export", "🔄"),
    "admin": ("Administrasi SDM", "event_note", "🗓️"),
    "settings": ("Pengaturan data", "settings", "⚙️"),
    "history": ("Riwayat Aktivitas", "history", "🕘"),
}


def esc(value) -> str:
    return html.escape(_s(value), quote=True).replace("$", "&#36;")


def html_block(markup: str):
    """Tampilkan HTML yang nilai dinamisnya sudah di-escape tanpa pemrosesan Markdown."""
    st.html(markup)


def page_head(title: str, subtitle: str, today: date):
    html_block(
        f'<div class="page-head"><div><h1>{esc(title)}</h1><p>{esc(subtitle)}</p></div>'
        f'<p class="asof">Data per {fmt_date(today)}</p></div>'
    )


def sparkline(values):
    peak = max(values, default=0) or 1
    bars = "".join(f'<i style="height:{max(2, round(v / peak * 28))}px"></i>' for v in values)
    return f'<div class="spark" aria-hidden="true">{bars}</div>'


def kpi_tile(label: str, value: str, foot: str, tone: str = "flat", spark: list[int] | None = None) -> str:
    return (
        f'<div class="kpi"><div class="kpi-l">{esc(label)}</div>'
        f'<div class="kpi-row"><div class="kpi-v">{esc(value)}</div>{sparkline(spark) if spark else ""}</div>'
        f'<div class="kpi-f {tone}">{esc(foot)}</div></div>'
    )


def id_card(rec: dict, tenure: str = "") -> str:
    """Kartu karyawan bergaya ID card dengan cap status, dipakai di pratinjau dan panel detail."""
    dept = _s(rec.get("department"))
    color = DEPT_COLOR.get(dept, "#66788c")
    name, position = _s(rec.get("name")).strip(), _s(rec.get("position")).strip()
    initials = "".join(w[0] for w in name.split()[:2]).upper() or "?"
    active = rec.get("status", "Aktif") == "Aktif"
    joined = parse_date(rec.get("joined"))
    stamp = "BELUM MULAI" if joined and joined > today_wib() else ("AKTIF" if active else "NONAKTIF")
    return (
        f'<div class="idcard"><div class="band" style="background:{color}"></div>'
        f'<div class="stamp {"on" if active else "off"}">{stamp}</div>'
        f'<div class="body"><div class="avatar" style="background:{color}">{esc(initials)}</div><div>'
        f'<div class="nm{"" if name else " ph"}">{esc(name or "Nama lengkap")}</div>'
        f'<div class="rl{"" if position else " ph"}">{esc(position or "Jabatan")}</div>'
        f'<span class="dept" style="color:{color};border-color:{color}">{esc(dept)}</span></div></div>'
        f'<div class="meta"><div>ID Karyawan<b>{esc(rec.get("employee_id") or "-")}</b></div>'
        f"<div>Bergabung<b>{esc(fmt_date(joined, short=True))}</b></div>"
        f"<div>Masa kerja<b>{esc(tenure or '-')}</b></div></div></div>"
    )


def checklist(items: list[tuple[str, str]]) -> str:
    icons = {"ok": "✓", "bad": "✕", "wait": "·"}
    return (
        '<ul class="chk">'
        + "".join(
            f'<li class="{lvl}"><b>{icons[lvl]}</b><span>{esc(text)}</span></li>' for lvl, text in items
        )
        + "</ul>"
    )


def agenda_card(title: str, frame: pd.DataFrame, detail_col: str, limit: int = 5) -> str:
    rows = ""
    for r in frame.head(limit).to_dict("records"):
        rows += (
            f'<div class="ag-row"><div>{esc(r["Nama"])}<small>{esc(r["Departemen"])}, {esc(r[detail_col])}</small></div>'
            f'<span class="ag-when">{esc(r["Waktu"])}</span></div>'
        )
    if not rows:
        rows = '<div class="ag-empty">Tidak ada jadwal pada rentang ini.</div>'
    elif len(frame) > limit:
        rows += f'<div class="ag-empty">dan {len(frame) - limit} lainnya</div>'
    return f'<div class="agenda"><div class="ag-title">{esc(title)}<span class="ag-count">{len(frame)}</span></div>{rows}</div>'


# ---- pesan, navigasi, dan callback -----------------------------------------
def goto(page: str):
    st.session_state["nav"] = page


def notify(message: str, icon: str = "✅"):
    st.session_state["_toast"] = (message, icon)


def flash():
    if "_toast" in st.session_state:
        message, icon = st.session_state.pop("_toast")
        st.toast(plain(message), icon=icon)


def bump():
    """Naikkan penghitung agar tabel/form dibuat ulang (pilihan baris tidak salah sasaran)."""
    st.session_state["nonce"] = st.session_state.get("nonce", 0) + 1


def done(message: str, icon: str = "✅"):
    notify(message, icon)
    new_snapshot()
    st.rerun()


def segmented(label: str, options: list[str], key: str, default: str | None = None) -> str:
    default = default or options[0]
    return st.radio(
        label, options, index=options.index(default), key=key, horizontal=True, label_visibility="collapsed"
    )


def employee_table(rows: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ID Karyawan": rows["employee_id"].tolist(),
            "Nama": rows["name"].tolist(),
            "Departemen": rows["department"].tolist(),
            "Jabatan": rows["position"].tolist(),
            "Tanggal Masuk": rows["joined_dt"].map(lambda d: fmt_date(d, True)).tolist(),
            "Masa kerja": rows["tenure_label"].tolist(),
            "Status": np.where(
                rows.is_active, "🟢 Aktif", np.where(rows.status.eq("Nonaktif"), "🔴 Nonaktif", "Belum mulai")
            ).tolist(),
            "Tanggal keluar": rows.exit_dt.map(lambda d: fmt_date(d, True)).tolist(),
            "Kontrak": rows.contract.tolist(),
            "Akhir kontrak": rows.end_dt.map(lambda d: fmt_date(d, True)).tolist(),
        }
    )


TABLE_CONFIG = {
    "ID Karyawan": st.column_config.TextColumn(width="small"),
    "Tanggal Masuk": st.column_config.TextColumn(width="medium"),
    "Masa kerja": st.column_config.TextColumn(width="small"),
    "Status": st.column_config.TextColumn(width="small"),
}


def empty_state():
    if not store().admin:
        st.info("Belum ada data karyawan. Hubungi admin untuk mengisi direktori.")
        return
    html_block(
        '<div class="panel empty"><h3>Belum ada data karyawan</h3>'
        "<p>Tambahkan karyawan pertama atau impor daftar dari Excel atau CSV.</p></div>"
    )
    a, b, _ = st.columns([1.5, 1.5, 2])
    a.button("Tambah karyawan", type="primary", on_click=goto, args=("add",), key="first_add")
    b.button("Impor data", on_click=goto, args=("io",), key="first_import")


def page_dashboard(df: pd.DataFrame, today: date):
    page_head("Dashboard Karyawan", f"Ringkasan tenaga kerja {COMPANY}", today)
    if df.empty:
        return empty_state()
    scope = st.multiselect(
        "Lingkup departemen", departments(), placeholder="Semua departemen", key="dash_scope"
    )
    view = df[df["department"].isin(scope)] if scope else df
    if view.empty:
        return st.info("Belum ada karyawan pada departemen yang dipilih.")

    summary = snap().overview(scope)
    k = summary["kpis"]
    cumulative, new = summary["trend"]
    delta = k["new90"] - k["prev90"]
    if delta:
        foot, tone = f"{delta:+d} dibanding 90 hari sebelumnya", ("up" if delta > 0 else "down")
    else:
        foot, tone = "Sama dengan 90 hari sebelumnya", "flat"
    tiles = [
        kpi_tile("Total rekaman", num(k["total"]), f"{k['depts']} departemen terisi"),
        kpi_tile(
            "Karyawan aktif",
            num(k["active"]),
            f"{k['inactive']} nonaktif · {k['future']} belum mulai",
            "up" if k["active"] / k["total"] >= 0.85 else "flat",
            spark=cumulative,
        ),
        kpi_tile("Masuk 90 hari terakhir", num(k["new90"]), foot, tone, spark=new),
        kpi_tile(
            "Masa kerja rata-rata",
            f"{num(k['avg_tenure'], 1)} th",
            f"{k['junior_share']:.0%} karyawan aktif belum 1 tahun",
        ),
    ]
    for col, tile in zip(st.columns(4, gap="medium"), tiles):
        with col:
            html_block(tile)

    st.write("")
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("Sebaran per departemen")
        st.altair_chart(chart_departments(view[view.joined_dt.le(pd.Timestamp(today))]), **STRETCH)
    with right:
        st.subheader("Masa kerja karyawan aktif")
        active = view[view["is_active"]]
        if active.empty:
            st.caption("Tidak ada karyawan aktif pada lingkup ini.")
        else:
            st.altair_chart(chart_tenure(active), **STRETCH)

    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("Karyawan masuk dan jumlah aktif")
        label = segmented("Granularitas", ["Bulanan", "Kuartalan", "Tahunan"], "dash_freq")
        freq = {"Bulanan": "MS", "Kuartalan": "QS", "Tahunan": "YS"}[label]
        series = snap().series(scope, freq)
        if series.empty:
            st.caption("Belum ada yang mulai bekerja.")
        else:
            st.altair_chart(chart_hiring(series, freq), **STRETCH)
        movement = summary["movement"]
        if movement["missing"]:
            st.warning(
                f"{movement['missing']} tanggal keluar belum diisi. Riwayat jumlah aktif, turnover dan retensi disembunyikan."
            )
        else:
            a, b = st.columns(2)
            for col, key, label in [(a, "turnover", "Turnover"), (b, "retention", "Retensi")]:
                val = movement[key]
                col.metric(label + " · 365 hari", num(val, 1) + "%" if val is not None else "—")
            st.caption(
                f"Sejak {fmt_date(movement['start'], True)} · {movement['opening']} aktif di awal, {movement['exits']} keluar, {movement['closing']} aktif hari ini. Garis menunjukkan jumlah aktif pada akhir periode."
            )
    with right:
        st.subheader("Temuan otomatis")
        items = "".join(
            f'<div class="ins {lvl}"><span class="bar"></span><div>{esc(text)}</div></div>'
            for lvl, text in summary["insights"]
        )
        html_block(f'<div class="panel">{items}</div>')

    st.subheader("Agenda 30 hari ke depan")
    agenda = summary["agenda"]
    for col, title, key, detail in zip(
        st.columns(4, gap="medium"),
        ("Hari jadi kerja", "Masa percobaan berakhir", "Karyawan akan mulai", "Kontrak berakhir"),
        ("anniversary", "probation", "starting", "contracts"),
        ("Masa kerja", "Jabatan", "Jabatan", "Kontrak"),
    ):
        with col:
            html_block(agenda_card(title, agenda[key], detail))
    st.write("")
    st.button("Buka agenda lengkap", on_click=goto, args=("analytics",), key="dash_agenda")

    st.subheader("Karyawan terbaru")
    latest = view[view.joined_dt.le(pd.Timestamp(today))].sort_values("joined_dt", ascending=False).head(8)
    st.dataframe(employee_table(latest), hide_index=True, column_config=TABLE_CONFIG, **STRETCH)


def contract_fields(a, b, today, row=None):
    key = (
        "add" + str(st.session_state.get("add_nonce", 0))
        if row is None
        else "edit" + row.employee_id + str(st.session_state.get("nonce", 0))
    )
    row = {} if row is None else row
    contract = a.selectbox(
        "Jenis kontrak",
        CONTRACTS,
        key=key + "contract",
        index=CONTRACTS.index(row.get("contract", "Belum tercatat")),
    )
    end = b.date_input(
        "Akhir kontrak",
        key=key + "end",
        value=parse_date(row.get("contract_end")),
        min_value=MIN_DATE,
        max_value=date(2100, 12, 31),
        format="DD/MM/YYYY",
    )
    exited = a.date_input(
        "Tanggal keluar",
        key=key + "exit",
        value=parse_date(row.get("exited")),
        min_value=MIN_DATE,
        max_value=today,
        format="DD/MM/YYYY",
        help="Tanggal efektif berhenti. Wajib bagi karyawan nonaktif.",
    )
    return dict(contract=contract, contract_end=end, exited=exited)


def employee_panel(df: pd.DataFrame, eid: str, today: date):
    row = df[df["employee_id"] == eid].iloc[0]
    left, right = st.columns([5, 6], gap="large")
    with left:
        html_block(id_card(row.to_dict(), row["tenure_label"]))
        history = store().history(eid, limit=4)
        st.caption("Aktivitas terakhir pada data ini")
        if history.empty:
            st.caption("Belum ada catatan.")
        else:
            show = history.assign(Waktu=history["ts"].map(wib_label))[["Waktu", "actor", "action", "detail"]]
            st.dataframe(
                show.rename(columns={"actor": "Pelaku", "action": "Aksi", "detail": "Detail"}),
                hide_index=True,
                **STRETCH,
            )
    with right:
        if not store().admin:
            return
        nonce = st.session_state.get("nonce", 0)
        edit, trash = st.tabs(["Data dan status", "Pindahkan ke Sampah"])
        with edit:
            with st.form(f"edit-{eid}-{nonce}"):
                a, b = st.columns(2)
                name = a.text_input("Nama", row["name"])
                position = b.text_input("Jabatan", row.position)
                dept = a.selectbox("Departemen", departments(), index=departments().index(row.department))
                status = b.selectbox("Status", STATUSES, index=STATUSES.index(row.status))
                joined = b.date_input(
                    "Tanggal masuk",
                    row.joined_dt.date(),
                    min_value=MIN_DATE,
                    max_value=max(today + timedelta(days=365), row.joined_dt.date()),
                    format="DD/MM/YYYY",
                )
                fields = contract_fields(a, b, today, row)
                st.caption(
                    "Saat menonaktifkan, isi tanggal keluar. Saat mengaktifkan kembali, kosongkan tanggal tersebut."
                )
                if st.form_submit_button("Simpan perubahan", type="primary"):
                    summary = store().update(
                        eid,
                        dict(
                            name=name,
                            department=dept,
                            position=position,
                            joined=joined,
                            status=status,
                            **fields,
                        ),
                        int(row.version),
                    )
                    done("Perubahan disimpan." if summary else "Tidak ada perubahan.")
        with trash:
            st.info("Data dan dokumen tetap disimpan. Pulihkan melalui Pengaturan data → Sampah.")
            st.text(eid)
            typed = st.text_input("Ketik ID untuk konfirmasi", key=f"del-{eid}-{nonce}")
            if st.button("Pindahkan ke Sampah", disabled=typed.strip() != eid, key=f"delbtn-{eid}-{nonce}"):
                store().archive({eid: int(row.version)})
                done("Data dipindahkan ke Sampah.", "🗑️")


def bulk_panel(df: pd.DataFrame, ids: list[str]):
    chosen = df[df["employee_id"].isin(ids)]
    nonce = st.session_state.get("nonce", 0)
    names = ", ".join(chosen["name"].head(6)) + (
        f", dan {len(chosen) - 6} lainnya" if len(chosen) > 6 else ""
    )
    st.markdown(f"**{len(ids)} karyawan dipilih**")
    st.text(names)
    action = st.radio(
        "Tindakan massal",
        ["Ubah status", "Pindahkan departemen", "Pindahkan ke Sampah"],
        horizontal=True,
        key=f"bulk-action-{nonce}",
    )
    if action == "Ubah status":
        value = st.selectbox("Status baru", STATUSES, key=f"bulk-status-{nonce}")
        exited = (
            st.date_input(
                "Tanggal keluar bersama",
                value=None,
                min_value=MIN_DATE,
                max_value=today_wib(),
                format="DD/MM/YYYY",
            )
            if value == "Nonaktif"
            else None
        )
        if st.button("Terapkan ke semua yang dipilih", type="primary", key=f"bulk-go-s-{nonce}"):
            done(
                f"Status {store().bulk(versions(chosen), dict(status=value, exited=exited))} karyawan diubah menjadi {value}."
            )
    elif action == "Pindahkan departemen":
        value = st.selectbox("Departemen baru", departments(), key=f"bulk-dept-{nonce}")
        if st.button("Terapkan ke semua yang dipilih", type="primary", key=f"bulk-go-d-{nonce}"):
            done(f"{store().bulk(versions(chosen), dict(department=value))} karyawan dipindahkan ke {value}.")
    else:
        st.warning(f"{len(ids)} data akan dipindahkan ke Sampah dan bisa dipulihkan.")
        typed = st.text_input("Ketik HAPUS untuk konfirmasi", key=f"bulk-del-{nonce}")
        if st.button("Hapus karyawan terpilih", disabled=typed.strip() != "HAPUS", key=f"bulk-go-x-{nonce}"):
            done(
                f"{store().archive(versions(chosen), action='Hapus massal')} karyawan dipindahkan ke Sampah.",
                "🗑️",
            )


def _step_page(delta: int, pages: int):
    st.session_state["dir_page"] = min(max(1, st.session_state.get("dir_page", 1) + delta), pages)


def page_directory(df: pd.DataFrame, today: date):
    page_head(
        "Direktori Karyawan",
        "Cari, saring, dan kelola data karyawan. Pilih baris untuk membuka kartu dan tindakan.",
        today,
    )
    if df.empty:
        return empty_state()
    c1, c2, c3 = st.columns([3, 2, 2])
    query = c1.text_input("Cari karyawan", placeholder="Nama, ID, jabatan, atau departemen", key="dir_q")
    depts = c2.multiselect("Departemen", departments(), placeholder="Semua", key="dir_dept")
    status = c3.selectbox("Status", ["Semua", "Aktif", "Nonaktif", "Belum mulai"], key="dir_status")
    c4, c5, c6 = st.columns([3, 2, 2])
    year_options = sorted((int(y) for y in df["join_year"].dropna().unique()), reverse=True)
    years = c4.multiselect("Tahun masuk", year_options, placeholder="Semua", key="dir_year")
    sort_by = c5.selectbox(
        "Urutkan", (["Paling relevan"] if query.strip() else []) + list(SORT_OPTIONS), key="dir_sort"
    )
    size = c6.selectbox("Baris per halaman", [10, 25, 50, 100], index=1, key="dir_size")

    res = df
    if depts:
        res = res[res["department"].isin(depts)]
    if status == "Aktif":
        res = res[res.is_active]
    elif status == "Belum mulai":
        res = res[res.joined_dt.gt(pd.Timestamp(today))]
    elif status == "Nonaktif":
        res = res[res.status.eq("Nonaktif")]
    if years:
        res = res[res["join_year"].isin(years)]
    mode = "all"
    if query.strip():
        res, mode = search_employees(res, query)
    res = sort_frame(res, sort_by)

    if res.empty:
        return st.info("Tidak ada karyawan yang cocok. Coba kata kunci lain atau longgarkan filter.")
    st.caption(
        f"{len(res)} dari {len(df)} karyawan"
        + (f". Menampilkan hasil serupa untuk “{plain(query.strip())}”." if mode == "fuzzy" else "")
    )

    pages = max(1, -(-len(res) // size))
    sig = repr((query, depts, status, years, sort_by, size))
    if st.session_state.get("dir_sig") != sig:  # filter berubah: kembali ke halaman pertama
        st.session_state.update(dir_sig=sig, dir_page=1)
    page_no = min(max(1, st.session_state.get("dir_page", 1)), pages)
    view = res.iloc[(page_no - 1) * size : page_no * size]

    table = employee_table(view)
    if SELECT_OK:
        key = (
            "dir_tbl_"
            + hashlib.md5(f"{sig}|{page_no}|{st.session_state.get('nonce', 0)}".encode()).hexdigest()[:10]
        )
        event = st.dataframe(
            table,
            hide_index=True,
            column_config=TABLE_CONFIG,
            on_select="rerun",
            selection_mode="multi-row",
            key=key,
            height=min(40 + 35 * len(table), 560),
            **STRETCH,
        )
        ids = view.iloc[[i for i in event.selection.rows if i < len(view)]]["employee_id"].tolist()
    else:  # Streamlit lama: pilih lewat kotak pilihan
        st.dataframe(table, hide_index=True, column_config=TABLE_CONFIG, **STRETCH)
        one = st.selectbox("Pilih karyawan", [""] + view["employee_id"].tolist(), key="dir_pick")
        ids = [one] if one else []

    p1, p2, p3 = st.columns([1, 2, 1])
    p1.button("Sebelumnya", on_click=_step_page, args=(-1, pages), disabled=page_no <= 1, key="dir_prev")
    p2.markdown(f'<div class="pager">Halaman {page_no} dari {pages}</div>', unsafe_allow_html=True)
    p3.button("Berikutnya", on_click=_step_page, args=(1, pages), disabled=page_no >= pages, key="dir_next")

    st.divider()
    if not ids:
        html_block(
            '<div class="hint">Pilih satu baris pada tabel untuk membuka kartu karyawan serta mengubah, menonaktifkan, '
            "atau menghapusnya. Pilih beberapa baris untuk tindakan massal.</div>"
        )
    elif len(ids) == 1:
        employee_panel(df, ids[0], today)
    elif store().admin:
        bulk_panel(df, ids)


def position_options(df: pd.DataFrame, dept: str) -> list[str]:
    """Jabatan yang sudah dipakai di departemen itu (terbanyak dulu) ditambah katalog baku."""
    seen, out = set(), []
    for p in df[df["department"] == dept]["position"].value_counts().index.tolist() + POSITION_CATALOG.get(
        dept, []
    ):
        if norm_text(p) not in seen:
            seen.add(norm_text(p))
            out.append(p)
    return out


def page_add(df: pd.DataFrame, today: date):
    page_head("Tambah Karyawan", "ID, nama, dan jabatan diperiksa otomatis sebelum disimpan.", today)
    nonce = st.session_state.get("add_nonce", 0)
    other = "Lainnya (ketik manual)"
    form, side = st.columns([3, 2], gap="large")
    with form:
        dept = st.selectbox("Departemen", departments(), key=f"add_dept_{nonce}")
        suggestion = suggest_employee_id(dept)
        a, b = st.columns(2)
        eid = a.text_input(
            "ID Karyawan",
            value=suggestion,
            key=f"add_id_{nonce}_{dept}",
            help="Disarankan otomatis: kode departemen dan nomor urut berikutnya. Boleh diubah.",
        )
        name = b.text_input("Nama lengkap", key=f"add_name_{nonce}", placeholder="Contoh: Ani Lestari")
        choice = a.selectbox("Jabatan", position_options(df, dept) + [other], key=f"add_pos_{nonce}_{dept}")
        custom = b.text_input(
            "Nama jabatan baru",
            key=f"add_custom_{nonce}_{dept}",
            disabled=choice != other,
            placeholder="Isi bila memilih Lainnya",
        )
        joined = a.date_input(
            "Tanggal masuk",
            value=today,
            min_value=MIN_DATE,
            max_value=today + timedelta(days=365),
            key=f"add_join_{nonce}",
            format="DD/MM/YYYY",
        )
        status = b.selectbox("Status", STATUSES, key=f"add_status_{nonce}")

        fields = contract_fields(a, b, today)
        position = custom if choice == other else choice
        rec, errors, _ = clean_record(
            {
                "employee_id": eid,
                "name": name,
                "department": dept,
                "position": position,
                "joined": joined,
                "status": status,
                **fields,
            },
            today=today,
            departments=snap().master,
        )
        if rec["employee_id"] in snap().get(
            "reserved_ids", lambda: {x.upper() for x in snap().raw["employee_id"]}
        ):
            errors.append(
                (
                    "employee_id",
                    "invalid",
                    f"ID {rec['employee_id']} sudah digunakan. ID tersedia berikutnya: {suggestion}.",
                )
            )
        for field, kind, message in errors:
            if field in fields and kind == "invalid":
                st.error(message)
        checking = pending_name(rec["name"])
        similar = (
            snap().get(("similar", rec["name"]), lambda: similar_employees(df, rec["name"]))
            if rec["name"] and not checking
            else []
        )
        confirmed = True
        if similar:
            lines = ", ".join(
                f"{s['name']} ({s['id']}, {s['department']}, mirip {s['ratio']:.0%})" for s in similar
            )
            st.warning("Nama mirip dengan data yang sudah ada.")
            st.text(lines)
            confirmed = st.checkbox(
                "Ini orang yang berbeda, tetap simpan",
                key=f"add_ok_{nonce}_{hashlib.sha256(lines.encode() + name.encode()).hexdigest()}",
            )
        blocking = checking or bool(errors) or not confirmed
        if st.button("Simpan karyawan", type="primary", disabled=blocking, key=f"add_go_{nonce}"):
            try:
                store().insert(rec)
                st.session_state["add_nonce"] = nonce + 1
                done(f"{rec['name']} ditambahkan dengan ID {rec['employee_id']}.")
            except (ValueError, sqlite3.Error) as error:
                fault(error)
        missing = [FIELD_LABEL[f] for f, kind, _ in errors if kind == "required"]
        if missing:
            st.caption("Lengkapi dulu: " + ", ".join(missing) + ".")

    with side:
        st.markdown("**Pratinjau kartu karyawan**")
        joined_on = parse_date(rec["joined"])
        html_block(
            id_card(
                rec,
                tenure_text(months_between(joined_on, fields["exited"] or today))
                if joined_on and joined_on <= today and (status == "Aktif" or fields["exited"])
                else "",
            )
        )
        by_field = {}
        for field, kind, message in errors:
            by_field.setdefault(field, (kind, message))
        items = []
        for field, ok_text in (
            ("employee_id", f"ID {rec['employee_id']} valid dan belum dipakai"),
            (
                "name",
                "Nama terisi"
                + (f" (dirapikan menjadi {rec['name']})" if rec["name"] != _s(name).strip() else ""),
            ),
            ("position", "Jabatan terisi"),
            ("joined", f"Tanggal masuk {fmt_date(parse_date(rec['joined']), short=True)}"),
        ):
            kind, message = by_field.get(field, ("ok", ok_text))
            items.append(
                (
                    "ok" if kind == "ok" else ("wait" if kind == "required" else "bad"),
                    ok_text
                    if kind == "ok"
                    else (f"{FIELD_LABEL[field]} belum diisi" if kind == "required" else message),
                )
            )
        html_block(checklist(items))


def page_analytics(df: pd.DataFrame, today: date):
    page_head("Analitik HR", "Tren perekrutan, agenda administrasi, dan kontrol kualitas data.", today)
    if df.empty:
        return empty_state()
    tab_trend, tab_agenda, tab_quality = st.tabs(["Tren dan komposisi", "Agenda HR", "Kualitas data"])

    with tab_trend:
        scope = st.multiselect(
            "Lingkup departemen", departments(), placeholder="Semua departemen", key="an_scope"
        )
        view = df[df["department"].isin(scope)] if scope else df
        st.subheader("Ringkasan per departemen")
        st.dataframe(
            department_summary(view),
            hide_index=True,
            **STRETCH,
            column_config={
                "% Aktif": st.column_config.ProgressColumn(
                    "% Aktif", min_value=0, max_value=100, format="%.0f%%"
                ),
                "Rata-rata masa kerja aktif (tahun)": st.column_config.NumberColumn(
                    "Masa kerja rata-rata (tahun)", format="%.1f"
                ),
            },
        )
        left, right = st.columns([3, 2], gap="large")
        with left:
            st.subheader("Karyawan masuk per tahun")
            st.altair_chart(chart_heatmap(view[view.joined_dt.le(pd.Timestamp(today))]), **STRETCH)
        with right:
            st.subheader("Jabatan terbanyak")
            st.altair_chart(chart_positions(view), **STRETCH)

    with tab_agenda:
        horizon = st.slider("Rentang waktu ke depan (hari)", 7, 180, 30, key="an_horizon")
        agenda = (
            snap().overview(())["agenda"]
            if horizon == 30
            else snap().get(("agenda", horizon), lambda: build_agenda(df, today, horizon))
        )
        sections = (
            ("contracts", "Kontrak berakhir", "Periksa rencana perpanjangan PKWT dan magang.", "Berakhir"),
            (
                "anniversary",
                "Hari jadi kerja",
                "Karyawan aktif yang genap setahun, dua tahun, dan seterusnya. Cocok untuk ucapan atau penghargaan.",
                "Tanggal",
            ),
            (
                "probation",
                "Masa percobaan berakhir",
                f"Simulasi PKWTT saja, {PROBATION_DAYS} hari sejak tanggal masuk. Siapkan evaluasi dan keputusan pengangkatan.",
                "Masa percobaan berakhir",
            ),
            (
                "starting",
                "Karyawan akan mulai bekerja",
                "Tanggal masuk di masa depan. Siapkan akun, perlengkapan, dan jadwal orientasi.",
                "Mulai bekerja",
            ),
        )
        for key, title, caption, date_col in sections:
            frame = agenda[key]
            st.subheader(f"{title} ({len(frame)})")
            st.caption(caption)
            if frame.empty:
                st.caption("Tidak ada jadwal pada rentang ini.")
            else:
                st.dataframe(
                    frame.assign(**{date_col: frame[date_col].map(fmt_date)}), hide_index=True, **STRETCH
                )

    with tab_quality:
        issues = snap().overview(())["issues"]
        counts = issues["Prioritas"].value_counts()
        tiles = [
            kpi_tile(
                "Perlu tindakan", str(counts.get("Perlu tindakan", 0)), "Salah catat yang hampir pasti keliru"
            ),
            kpi_tile("Perlu ditinjau", str(counts.get("Tinjau", 0)), "Kemungkinan duplikat atau salah ketik"),
            kpi_tile("Informasi", str(counts.get("Info", 0)), "Bukan kesalahan, hanya perlu diketahui"),
        ]
        for col, tile in zip(st.columns(3, gap="medium"), tiles):
            with col:
                html_block(tile)
        st.write("")
        if issues.empty:
            st.success("Tidak ada temuan. Data siap dipakai untuk pelaporan.")
        else:
            st.dataframe(issues, hide_index=True, **STRETCH)
        groups = snap().get("groups", lambda: position_variants(df))
        if groups:
            st.subheader("Seragamkan penulisan jabatan")
            st.caption(
                "Bentuk yang paling banyak dipakai dijadikan baku. Setiap perubahan tercatat di riwayat aktivitas."
            )
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Ditulis sebagai": ", ".join(g["variants"]),
                            "Menjadi": g["canonical"],
                            "Jumlah data": g["count"],
                        }
                        for g in groups
                    ]
                ),
                hide_index=True,
                **STRETCH,
            )
            if store().admin and st.button("Terapkan standardisasi", type="primary", key="an_std"):
                done(f"{store().standardize(groups, snap().revision)} jabatan diseragamkan.")
        with st.expander("Aturan pemeriksaan yang dipakai"):
            st.markdown(
                "- **Nama identik**: dua data atau lebih dengan nama setara, departemen dan tanggal masuk yang sama. M. dan Muh. termasuk kandidat Muhammad.\n"
                "- **Nama mirip**: kemiripan teks 90% atau lebih di departemen yang sama dengan tanggal masuk berselisih maksimal 30 hari. Data diurutkan lalu hanya tetangga "
                "terdekat yang dibandingkan, sehingga tetap cepat untuk data besar.\n"
                "- **Penulisan jabatan**: jabatan sama yang berbeda huruf besar-kecil atau spasi.\n"
                "- **Tanggal masuk mendatang**: karyawan yang belum mulai bekerja.\n"
                "- **Status mencurigakan**: nonaktif padahal baru bergabung kurang dari 30 hari.\n"
                "- **Awalan ID tidak cocok**: misalnya ID berawalan FIN tetapi departemennya IT."
            )


def build_report(depts, status):
    data = snap().df
    if depts:
        data = data[data["department"].isin(depts)]
    if status == "Aktif":
        data = data[data.is_active]
    elif status == "Belum mulai":
        data = data[data.joined_dt.gt(pd.Timestamp(snap().today))]
    elif status == "Nonaktif":
        data = data[data.status.eq("Nonaktif")]
    labeled = export_frame(data)
    excel = excel_bytes({"Karyawan": labeled, "Ringkasan Departemen": department_summary(data)})
    csv = safe_export(labeled).to_csv(index=False).encode("utf-8-sig")
    return excel, csv, len(data)


def import_flow(df: pd.DataFrame, uploaded):
    try:
        plan = snap().get(
            ("import", hashlib.sha256(uploaded.getvalue()).hexdigest(), uploaded.name),
            lambda: plan_import(
                read_upload(uploaded),
                {r["employee_id"].upper(): r for r in snap().raw.to_dict("records")},
                snap().master,
                snap().today,
            ),
        )
    except Exception as error:  # file rusak, kolom kurang, terlalu besar, dll.
        return fault(error)
    counts = {s: sum(p["state"] == s for p in plan) for s in STATE_LABEL}
    summary = (
        ("Total baris", len(plan), "Baris data terbaca"),
        ("Baru", counts["new"], "Siap ditambahkan"),
        ("ID sudah ada", counts["exists"], "Sudah terdaftar di basis data"),
        ("Ditolak", counts["error"], "Perlu diperbaiki di file"),
    )
    for col, (label, value, foot) in zip(st.columns(4, gap="medium"), summary):
        with col:
            html_block(kpi_tile(label, num(value), foot, "down" if label == "Ditolak" and value else "flat"))
    st.write("")
    report = plan_report(plan)
    shown = segmented("Tampilkan", ["Semua"] + list(STATE_LABEL.values()), "imp_filter")
    table = (report if shown == "Semua" else report[report["Hasil"] == shown]).copy()
    table["Hasil"] = table["Hasil"].map(
        {"Baru": "🟢 Baru", "ID sudah ada": "🟡 ID sudah ada", "Ditolak": "🔴 Ditolak"}
    )
    st.dataframe(
        table,
        hide_index=True,
        **STRETCH,
        column_config={"Catatan": st.column_config.TextColumn(width="large")},
    )
    if counts["error"]:
        rejected = report[report["Hasil"] == "Ditolak"]
        st.download_button(
            "Unduh laporan baris bermasalah (CSV)",
            safe_export(rejected).to_csv(index=False).encode("utf-8-sig"),
            "laporan_impor_bermasalah.csv",
            mime="text/csv",
            key="imp_errors",
        )
    o1, o2 = st.columns(2)
    exists_choice = o1.radio(
        "Jika ID sudah ada", ["Lewati", "Perbarui data", "Batalkan impor"], key="imp_exists"
    )
    error_choice = o2.radio(
        "Jika ada baris bermasalah",
        ["Lewati, impor baris valid saja", "Batalkan seluruh impor"],
        key="imp_error",
    )
    will_write = counts["new"] + (counts["exists"] if exists_choice == "Perbarui data" else 0)
    if st.button(f"Impor {will_write} baris", type="primary", disabled=will_write == 0, key="imp_go"):
        try:
            result = store().apply_import(
                plan,
                snap().revision,
                {"Lewati": "skip", "Perbarui data": "update", "Batalkan impor": "abort"}[exists_choice],
                "abort" if error_choice.startswith("Batalkan") else "skip",
            )
            st.session_state["upload_nonce"] = st.session_state.get("upload_nonce", 0) + 1
            done(
                f"Impor selesai: {result['inserted']} baru, {result['updated']} diperbarui, "
                f"{result['skipped']} dilewati, {result['rejected']} ditolak."
            )
        except (ValueError, sqlite3.Error) as error:
            st.error(str(error))


def page_io(df: pd.DataFrame, today: date):
    page_head(
        "Impor dan Ekspor", "Muat data dari Excel atau CSV dengan validasi penuh, lalu unduh laporan.", today
    )
    tab_in, tab_out = st.tabs(["Impor data", "Ekspor laporan"])
    with tab_in:
        st.download_button(
            "Unduh template Excel",
            snap().get("tpl", lambda: template_bytes(departments())),
            "template_karyawan.xlsx",
            mime=XLSX_MIME,
            key="tpl",
        )
        st.caption(
            "Judul kolom fleksibel (misalnya NIP, Nama Lengkap, Divisi). Sinonim departemen seperti Keuangan atau SDM, "
            "tanggal DD/MM/YYYY, dan CSV berpemisah titik koma ikut dikenali. Semua baris diperiksa sebelum ada yang disimpan."
        )
        uploaded = st.file_uploader(
            "Pilih file Excel (.xlsx) atau CSV",
            type=["xlsx", "csv"],
            key=f"upload_{st.session_state.get('upload_nonce', 0)}",
        )
        if uploaded:
            import_flow(df, uploaded)
    with tab_out:
        c1, c2 = st.columns(2)
        depts = c1.multiselect("Departemen", departments(), placeholder="Semua", key="ex_dept")
        status = c2.selectbox("Status", ["Semua", "Aktif", "Nonaktif", "Belum mulai"], key="ex_status")
        if not st.checkbox("Siapkan file unduhan", key="generate_report"):
            return
        excel, csv, count = snap().get(
            ("report", tuple(depts), status), lambda: build_report(tuple(depts), status)
        )
        st.caption(
            f"{count} karyawan akan diekspor. File Excel berisi sheet Karyawan dan Ringkasan Departemen."
        )
        d1, d2, _ = st.columns([1.4, 1, 2])
        d1.download_button(
            "Unduh Excel",
            excel,
            f"laporan_karyawan_{today:%Y%m%d}.xlsx",
            mime=XLSX_MIME,
            type="primary",
            disabled=count == 0,
            key="dl_xlsx",
        )
        d2.download_button(
            "Unduh CSV",
            csv,
            f"laporan_karyawan_{today:%Y%m%d}.csv",
            mime="text/csv",
            disabled=count == 0,
            key="dl_csv",
        )


def page_history(df: pd.DataFrame, today: date):
    page_head("Riwayat Aktivitas", "Catatan setiap penambahan, perubahan, dan penghapusan data.", today)
    logs = store().history()
    if logs.empty:
        return st.info(
            "Belum ada aktivitas. Tambah, ubah, atau impor data dan catatannya akan muncul di sini."
        )
    t = pd.Timestamp(today)
    last = logs["ts"].iloc[0]
    tiles = [
        kpi_tile("Total aktivitas", num(len(logs)), "Sejak basis data dibuat"),
        kpi_tile("Aktivitas hari ini", num(int((logs["ts"] >= t).sum())), "Sejak pukul 00.00"),
        kpi_tile("Aktivitas terakhir", fmt_date(last.date(), short=True), f"Pukul {last:%H.%M}"),
    ]
    for col, tile in zip(st.columns(3, gap="medium"), tiles):
        with col:
            html_block(tile)
    st.write("")
    f1, f2, f3 = st.columns([2, 3, 2])
    actions = f1.multiselect(
        "Jenis aksi", sorted(logs["action"].unique()), placeholder="Semua aksi", key="hist_action"
    )
    query = f2.text_input(
        "Cari ID, pelaku atau detail", placeholder="Contoh: FIN-003 atau Departemen", key="hist_q"
    )
    period = f3.selectbox(
        "Periode", ["Semua waktu", "Hari ini", "7 hari terakhir", "30 hari terakhir"], key="hist_period"
    )
    if actions:
        logs = logs[logs["action"].isin(actions)]
    if query.strip():
        q = query.strip().lower()
        logs = logs[
            logs.actor.str.lower().str.contains(q, regex=False)
            | logs["employee_id"].str.lower().str.contains(q, regex=False)
            | logs["detail"].str.lower().str.contains(q, regex=False)
        ]
    days = {"Hari ini": 0, "7 hari terakhir": 6, "30 hari terakhir": 29}.get(period)
    if days is not None:
        logs = logs[logs["ts"] >= t - pd.Timedelta(days=days)]
    if logs.empty:
        return st.info("Tidak ada aktivitas yang cocok dengan filter.")
    st.subheader("Aktivitas per hari")
    st.altair_chart(chart_activity(logs[logs["ts"] >= t - pd.Timedelta(days=59)]), **STRETCH)
    st.subheader(f"Catatan ({len(logs)})")
    table = logs.rename(
        columns={
            "ts": "Waktu",
            "actor": "Pelaku",
            "action": "Aksi",
            "employee_id": "ID Karyawan",
            "detail": "Detail",
        }
    )[["Waktu", "Pelaku", "Aksi", "ID Karyawan", "Detail"]]
    table["Waktu"] = table["Waktu"].map(wib_label)
    st.dataframe(
        table,
        hide_index=True,
        **STRETCH,
        column_config={
            "Waktu": st.column_config.TextColumn(width="medium"),
            "Detail": st.column_config.TextColumn(width="large"),
        },
    )
    st.download_button(
        "Unduh riwayat (CSV)",
        safe_export(table).to_csv(index=False).encode("utf-8-sig"),
        f"riwayat_aktivitas_{today:%Y%m%d}.csv",
        mime="text/csv",
        key="dl_hist",
    )
    st.caption("Riwayat disimpan di SQLite dan dapat diubah oleh pemilik berkas database.")


PAGES = {
    "dashboard": page_dashboard,
    "directory": page_directory,
    "add": page_add,
    "analytics": page_analytics,
    "io": page_io,
    "history": page_history,
}


def wib_label(d):
    return f"{fmt_date(d, True)} · {d:%H.%M.%S} WIB"


def select_employee(df):
    if df.empty:
        st.info("Tambahkan karyawan terlebih dahulu.")
        return None
    labels = dict(zip(df.employee_id, df["name"]))
    eid = st.selectbox(
        "Karyawan", list(labels), format_func=lambda x: f"{x}  ·  {labels[x]}", key="office_id"
    )
    return eid, int(df.loc[df.employee_id == eid, "version"].iloc[0])


def show_register(frame, filename):
    if frame.empty:
        st.caption("Belum ada catatan.")
        return
    labels = {
        "id": "No.",
        "employee_id": "ID Karyawan",
        "name": "Nama",
        "kind": "Jenis",
        "starts": "Mulai",
        "ends": "Selesai",
        "reason": "Alasan",
        "state": "Status",
        "number": "Nomor surat",
        "issued": "Terbit",
        "subject": "Perihal",
        "recipient": "Tujuan",
        "filename": "Dokumen",
        "uploaded": "Diunggah",
        "ukuran": "Ukuran (byte)",
    }
    table = frame.copy()
    for c in ("starts", "ends", "issued"):
        if c in table:
            table[c] = table[c].map(lambda v: fmt_date(parse_date(v), True))
    if "uploaded" in table:
        table["uploaded"] = table.uploaded.map(lambda v: wib_label(datetime.fromisoformat(v)))
    table = table.rename(columns=labels)
    st.dataframe(table, hide_index=True, **STRETCH)
    st.download_button(
        "Unduh register CSV",
        safe_export(table).to_csv(index=False).encode("utf-8-sig"),
        filename + ".csv",
        "text/csv",
        key=filename,
    )


def page_admin(df, today):
    page_head("Administrasi SDM", "Kelola pengajuan, register surat, dan arsip per karyawan.", today)
    service = segmented("Layanan", ["Cuti dan izin", "Surat keluar", "Dokumen"], "service")
    who = select_employee(df)
    if not who:
        return
    eid, ver = who
    nonce = st.session_state.get("nonce", 0)
    if service == "Cuti dan izin":
        with st.form(f"leave-{nonce}-{eid}"):
            a, b, c = st.columns(3)
            kind = a.selectbox("Jenis", ["Cuti", "Izin"])
            start = b.date_input("Mulai", today, format="DD/MM/YYYY")
            end = c.date_input("Selesai", today, format="DD/MM/YYYY")
            reason = st.text_input("Alasan", max_chars=250)
            if st.form_submit_button("Catat pengajuan", type="primary"):
                store().request(eid, ver, kind, start, end, reason)
                done("Pengajuan dicatat.")
        frame = store().register("requests")
        st.subheader("Register cuti dan izin")
        show_register(frame, "cuti_izin")
        options = frame[frame.state.isin(["Menunggu", "Disetujui"]) & frame.employee_id.eq(eid)]
        if len(options):
            st.caption("Keputusan untuk karyawan yang dipilih di atas")
            labels = {
                r.id: f"#{r.id} · {r.kind} · {r.starts} – {r.ends} · {r.state}" for r in options.itertuples()
            }
            rid = st.selectbox("Pengajuan", list(labels), format_func=labels.get)
            choices = (
                ["Dibatalkan"]
                if options.set_index("id").at[rid, "state"] == "Disetujui"
                else ["Disetujui", "Ditolak", "Dibatalkan"]
            )
            choice = st.selectbox("Keputusan", choices)
            if st.button("Simpan keputusan"):
                store().decide(rid, choice, snap().revision)
                done("Keputusan tersimpan.")
    elif service == "Surat keluar":
        st.caption("Nomor urut dibuat saat disimpan dan dimulai lagi dari 0001 setiap tahun.")
        with st.form(f"letter-{nonce}-{eid}"):
            subject = st.text_input("Perihal", max_chars=200)
            recipient = st.text_input("Tujuan surat", max_chars=150)
            if st.form_submit_button("Terbitkan nomor", type="primary"):
                number = store().letter(eid, ver, subject, recipient)
                done(f"Nomor surat {number} tercatat.")
        st.subheader("Register surat keluar")
        show_register(store().register("letters"), "surat_keluar")
    else:
        st.caption("Simpan PDF, JPEG, atau PNG hingga 5 MB per dokumen.")
        upload = st.file_uploader(
            "Dokumen karyawan", type=["pdf", "jpg", "jpeg", "png"], key=f"file-{eid}-{nonce}"
        )
        if st.button("Simpan dokumen", type="primary", disabled=upload is None):
            store().upload(eid, ver, upload.name, upload.getvalue())
            done("Dokumen disimpan.")
        frame = store().register("documents")
        subset = frame[frame.employee_id.eq(eid)]
        show_register(subset, "dokumen")
        if len(subset):
            labels = {r.id: f"#{r.id} · {r.filename}" for r in subset.itertuples()}
            key = st.selectbox("Pilih dokumen", list(labels), format_func=labels.get)
            name, blob = store().download(key)
            st.download_button("Unduh dokumen", blob, name, "application/octet-stream")


def page_settings(df, today):
    page_head("Pengaturan data", "Kelola departemen, pemulihan data, dan cadangan SQLite.", today)
    service = segmented("Menu data", ["Departemen", "Sampah", "Cadangan"], "settings_page")
    if service == "Departemen":
        st.dataframe(
            pd.DataFrame(snap().master.items(), columns=["Departemen", "Kode ID"]), hide_index=True, **STRETCH
        )
        old = st.selectbox(
            "Entri", [None] + departments(), format_func=lambda x: "Tambah departemen" if x is None else x
        )
        with st.form(f"department-{old}-{snap().revision}"):
            a, b = st.columns(2)
            name = a.text_input("Nama departemen", old or "", max_chars=60)
            code = b.text_input("Kode ID", snap().master.get(old, ""), max_chars=8)
            st.caption(
                "Nama baru diterapkan juga pada karyawan dalam Sampah. Kode baru hanya dipakai untuk saran ID berikutnya."
            )
            if st.form_submit_button("Simpan departemen", type="primary"):
                store().department(name, code, old, snap().revision)
                done("Master departemen disimpan.")
    elif service == "Sampah":
        trash = snap().trash
        if trash.empty:
            return st.info("Sampah kosong.")
        table = export_frame(trash)
        table["Dihapus"] = trash.deleted_at.map(lambda x: wib_label(datetime.fromisoformat(x)))
        st.dataframe(table, hide_index=True, **STRETCH)
        all_rows = st.checkbox("Pilih semua data di Sampah")
        ids = (
            trash.employee_id.tolist()
            if all_rows
            else st.multiselect("ID yang akan dipulihkan", trash.employee_id.tolist())
        )
        if st.button("Pulihkan", type="primary", disabled=not ids):
            count = store().archive(versions(trash[trash.employee_id.isin(ids)]), recover=True)
            done(f"{count} data dipulihkan beserta dokumen dan riwayatnya.")
    else:
        st.caption("Cadangan mencakup seluruh data, Sampah, dokumen, dan riwayat. Simpan di tempat privat.")
        if st.button("Siapkan cadangan"):
            blob = store().backup()
            st.session_state["_backup"] = (snap().revision, blob)

        if "_backup" in st.session_state and st.session_state["_backup"][0] == snap().revision:
            st.download_button("Unduh cadangan", st.session_state["_backup"][1], f"sdm_{today:%Y%m%d}.db")
        if "_before" in st.session_state:
            st.download_button(
                "Unduh data sebelum pemulihan", st.session_state["_before"], "sebelum_pemulihan.db"
            )
        st.subheader("Pulihkan database")
        st.warning(
            "Pemulihan mengganti seluruh database termasuk riwayat. Gunakan hanya cadangan tepercaya. Unduh cadangan terbaru terlebih dahulu."
        )
        upload = st.file_uploader(
            "Cadangan versi 2 · maksimum 96 MB",
            type=["db", "sqlite", "sqlite3"],
            key=f"restore-{snap().revision}",
        )
        if upload:
            data = upload.getvalue()
            digest = hashlib.sha256(data).digest()
            confirm = st.text_input(
                "Ketik PULIHKAN untuk mengganti database", key=digest.hex() + snap().revision
            )
            if st.button("Pulihkan database", disabled=confirm != "PULIHKAN"):
                before = store().backup()
                store().restore(data, snap().revision)
                st.session_state["_before"] = before
                done("Database berhasil dipulihkan. Salinan sebelum pemulihan tersedia selama sesi ini.")


PAGES.update(admin=page_admin, settings=page_settings)


def allowed():
    return list(NAV) if store().admin else ["dashboard", "directory", "analytics", "history"]


def sidebar(df: pd.DataFrame):
    with st.sidebar:
        html_block(
            '<div class="brand"><div class="brand-mark">EM</div>'
            f'<div><div class="brand-name">{esc(COMPANY)}</div><div class="brand-sub">Administrasi SDM</div></div></div>'
        )

        def label(key: str) -> str:
            title, icon, emoji = NAV[key]
            return f":material/{icon}: {title}" if ICON_LABELS else f"{emoji} {title}"

        st.radio("Navigasi", allowed(), format_func=label, key="nav", label_visibility="collapsed")
        st.divider()
        html_block(f'<div style="font-size:13px;color:#d1ddee">{esc(store().actor.capitalize())} · WIB</div>')
        st.button("Keluar", key="sign_out", on_click=st.session_state.clear, **STRETCH)


def authorize():
    roles = configured_roles()
    now = monotonic()
    if "_store" in st.session_state:
        if store().role in roles and now - st.session_state.get("_last_seen", 0) < IDLE_SECONDS:
            st.session_state["_last_seen"] = now
            return
        st.session_state.clear()
        st.info("Sesi berakhir. Silakan masuk kembali.")
    _, panel, _ = st.columns([1, 2, 1])
    with panel:
        html_block(f'<div class="access-head"><small>ADMINISTRASI SDM</small><h1>{esc(COMPANY)}</h1></div>')
        if not roles:
            st.error("Login belum tersedia. Hubungi pengelola untuk melengkapi konfigurasi akses.")
            st.stop()
        with st.form("login", clear_on_submit=True):
            st.subheader("Masuk ke akun")
            account = st.selectbox("Akun", roles, format_func=str.capitalize)
            password = st.text_input("Kata sandi", type="password", autocomplete="current-password")
            submitted = st.form_submit_button("Masuk", type="primary", **STRETCH)
        if submitted:
            if now < st.session_state.get("_retry", 0):
                st.warning("Terlalu banyak percobaan. Tunggu satu menit sebelum mencoba lagi.")
            else:
                try:
                    account_store = login(account, password)
                except ValueError as error:
                    count = st.session_state.get("_failures", 0) + 1
                    st.session_state["_failures"] = count
                    if count % 5 == 0:
                        st.session_state["_retry"] = now + 60
                    st.error(str(error))
                else:
                    st.session_state.clear()
                    st.session_state.update(_store=account_store, _last_seen=now)
                    st.rerun()
    st.stop()


def main():
    st.set_page_config(
        page_title=APP_NAME if APP_NAME == COMPANY else f"{APP_NAME} | {COMPANY}",
        page_icon="🗂️",
        layout="wide",
    )
    st.markdown(CSS, unsafe_allow_html=True)
    try:
        authorize()
        today = today_wib()
        if "_snapshot" not in st.session_state:
            st.session_state["_snapshot"] = Snapshot(store(), today)
        if snap().revision != store().version():
            st.warning("Data berubah di sesi lain. Perubahan di formulir ini belum disimpan.")
            if st.button("Keluar", key="sign_out_stale"):
                st.session_state.clear()
                st.rerun()
            if st.button("Muat ulang data", type="primary"):
                new_snapshot()
                st.rerun()
            return
        if snap().today != today:
            st.session_state["_snapshot"] = Snapshot(store(), today)
        if st.session_state.get("nav") not in allowed():
            st.session_state["nav"] = "dashboard"
        sidebar(snap().df)
        flash()
        PAGES[st.session_state["nav"]](snap().df, today)
    except (sqlite3.Error, OSError):
        st.error("Penyimpanan tidak tersedia atau berkas tidak valid. Periksa database dan hak akses server.")
    except (ValueError, TypeError, OverflowError) as error:
        fault(error)
