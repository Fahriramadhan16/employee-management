from __future__ import annotations

import altair as alt
import pandas as pd

from validation import STATUSES, TENURE_BANDS, fmt_date

STATUS_SCALE = alt.Scale(domain=STATUSES, range=["#1f7a5c", "#c9654e"])
BLUES = ["#c4d8f0", "#86aede", "#417cc0", "#17304f"]


def chart_departments(df: pd.DataFrame):
    g = df.groupby(["department", "status"]).size().reset_index(name="jumlah")
    return (
        alt.Chart(g)
        .mark_bar(cornerRadiusEnd=3, size=20)
        .encode(
            y=alt.Y("department:N", sort="-x", title=None),
            x=alt.X("jumlah:Q", title="Jumlah karyawan", axis=alt.Axis(tickMinStep=1)),
            color=alt.Color("status:N", scale=STATUS_SCALE, legend=alt.Legend(orient="top", title=None)),
            tooltip=[
                alt.Tooltip("department:N", title="Departemen"),
                alt.Tooltip("status:N", title="Status"),
                alt.Tooltip("jumlah:Q", title="Jumlah"),
            ],
        )
        .properties(height=max(260, 32 * g["department"].nunique() + 120))
    )


def chart_tenure(df: pd.DataFrame):
    g = df.groupby("tenure_band", observed=False).size().reindex(TENURE_BANDS, fill_value=0).reset_index()
    g.columns = ["band", "jumlah"]
    g["persen"] = g["jumlah"] / max(g["jumlah"].sum(), 1)
    return (
        alt.Chart(g)
        .mark_arc(innerRadius=58, outerRadius=100, padAngle=0.02, cornerRadius=3)
        .encode(
            theta=alt.Theta("jumlah:Q", stack=True),
            color=alt.Color(
                "band:N",
                sort=TENURE_BANDS,
                scale=alt.Scale(domain=TENURE_BANDS, range=BLUES),
                legend=alt.Legend(orient="bottom", title=None, columns=2),
            ),
            tooltip=[
                alt.Tooltip("band:N", title="Masa kerja"),
                alt.Tooltip("jumlah:Q", title="Karyawan"),
                alt.Tooltip("persen:Q", title="Porsi", format=".0%"),
            ],
        )
        .properties(height=280)
    )


def chart_hiring(series, freq):
    base = alt.Chart(series).encode(
        x=alt.X("periode:O", sort=None, title=None, axis=alt.Axis(labelOverlap=True, labelAngle=-35))
    )
    tip = [
        alt.Tooltip("periode:O", title="Periode"),
        alt.Tooltip("masuk:Q", title="Masuk"),
        alt.Tooltip("keluar:Q", title="Keluar tercatat"),
    ]
    if "aktif" in series:
        tip.append(alt.Tooltip("aktif:Q", title="Aktif akhir periode"))
    bars = base.mark_bar(color="#8fb4e3", cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
        y=alt.Y("masuk:Q", title="Masuk per periode", axis=alt.Axis(tickMinStep=1)), tooltip=tip
    )
    if "aktif" not in series:
        return bars.properties(height=300)
    line = base.mark_line(color="#17304f", strokeWidth=2.5, point=len(series) <= 30).encode(
        y=alt.Y("aktif:Q", title="Aktif akhir periode", axis=alt.Axis(orient="right", tickMinStep=1)),
        tooltip=tip,
    )
    return alt.layer(bars, line).resolve_scale(y="independent").properties(height=300)


def chart_heatmap(df: pd.DataFrame):
    g = df.groupby(["department", "join_year"]).size().reset_index(name="jumlah")
    top = max(int(g["jumlah"].max()), 1) if len(g) else 1
    base = alt.Chart(g).encode(
        x=alt.X("join_year:O", title="Tahun masuk", axis=alt.Axis(labelAngle=0, labelOverlap=True)),
        y=alt.Y("department:N", sort="ascending", title=None),
    )
    rect = base.mark_rect(cornerRadius=3).encode(
        color=alt.Color("jumlah:Q", scale=alt.Scale(range=["#e3edf9", "#417cc0", "#17304f"]), legend=None),
        tooltip=[
            alt.Tooltip("department:N", title="Departemen"),
            alt.Tooltip("join_year:O", title="Tahun"),
            alt.Tooltip("jumlah:Q", title="Karyawan masuk"),
        ],
    )
    text = base.mark_text(fontSize=12, fontWeight=600).encode(
        text="jumlah:Q",
        color=alt.condition(alt.datum.jumlah > top / 2, alt.value("white"), alt.value("#17304f")),
    )
    return (rect + text).properties(height=max(260, 30 * g["department"].nunique() + 90))


def chart_positions(df: pd.DataFrame, top: int = 10):
    g = df.groupby("position").size().sort_values(ascending=False).head(top).reset_index(name="jumlah")
    return (
        alt.Chart(g)
        .mark_bar(color="#417cc0", cornerRadiusEnd=3, size=18)
        .encode(
            y=alt.Y("position:N", sort="-x", title=None, axis=alt.Axis(labelLimit=220)),
            x=alt.X("jumlah:Q", title="Jumlah karyawan", axis=alt.Axis(tickMinStep=1)),
            tooltip=[alt.Tooltip("position:N", title="Jabatan"), alt.Tooltip("jumlah:Q", title="Karyawan")],
        )
        .properties(height=max(220, 28 * len(g) + 90))
    )


ACTION_GROUPS = ["Penambahan", "Perubahan", "Penghapusan"]


def action_group(action: str) -> str:
    if action.startswith("Hapus"):
        return "Penghapusan"
    return (
        "Penambahan" if action.startswith(("Tambah", "Impor")) and "perbarui" not in action else "Perubahan"
    )


def chart_activity(logs: pd.DataFrame):
    g = (
        logs.assign(day=logs["ts"].dt.floor("D"), group=logs["action"].map(action_group))
        .groupby(["day", "group"])
        .size()
        .reset_index(name="jumlah")
    )
    g["tanggal"] = g.day.map(lambda d: fmt_date(d, True))
    return (
        alt.Chart(g)
        .mark_bar(cornerRadiusTopLeft=2, cornerRadiusTopRight=2, size=22)
        .encode(
            x=alt.X("tanggal:O", sort=None, title=None, axis=alt.Axis(labelOverlap=True)),
            y=alt.Y("jumlah:Q", title="Aktivitas", axis=alt.Axis(tickMinStep=1)),
            color=alt.Color(
                "group:N",
                title=None,
                sort=ACTION_GROUPS,
                legend=alt.Legend(orient="top"),
                scale=alt.Scale(domain=ACTION_GROUPS, range=["#1f7a5c", "#417cc0", "#c9654e"]),
            ),
            tooltip=[
                alt.Tooltip("tanggal:O", title="Tanggal"),
                alt.Tooltip("group:N", title="Jenis"),
                alt.Tooltip("jumlah:Q", title="Jumlah"),
            ],
        )
        .properties(height=240)
    )
