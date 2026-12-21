from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from analytics import (
    build_agenda,
    enrich,
    find_quality_issues,
    hiring_series,
    next_anniversary,
    search_employees,
    similar_employees,
    workforce,
)
from dashboard import Snapshot
from validation import WIB, clean_record

DAY = date(2026, 12, 21)


def data(rows):
    records = []
    for i, raw in enumerate(rows):
        rec, errors, _ = clean_record(raw, today=DAY)
        assert not errors
        rec.update(employee_id=f"IT-{i:03d}", version=1)
        records.append(rec)
    return enrich(pd.DataFrame(records), DAY)


def test_wib():
    assert datetime(2026, 12, 20, 17, tzinfo=timezone.utc).astimezone(WIB).date() == DAY
    assert next_anniversary(date(2024, 2, 29), date(2025, 2, 25)) == date(2025, 2, 28)


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "Nonaktif"},
        {"status": "Nonaktif", "exited": "2017-01-01"},
        {"exited": "2020-02-02"},
        {"status": "Nonaktif", "exited": "2027-01-01"},
        {"contract": "PKWT"},
        {"contract": "PKWT", "contract_end": "2016-01-01"},
        {"contract": "PKWTT", "contract_end": "2027-01-01"},
    ],
)
def test_invalid_dates(rec, changes):
    assert clean_record(dict(rec, **changes), today=DAY)[1]


def test_headcount_retention(rec):
    df = data(
        [
            rec,
            dict(rec, status="Nonaktif", exited="2026-02-01"),
            dict(rec, joined="2026-12-01"),
            dict(rec, joined="2026-12-29"),
        ]
    )
    assert list(df.tenure_label)[1] == "8 th 1 bln"
    assert list(df.tenure_label)[-1] == "Belum mulai"
    result = workforce(df, DAY)
    assert result["opening"] == 2 and result["closing"] == 2 and result["exits"] == 1
    assert result["turnover"] == 50 and result["retention"] == 50
    for freq in ("MS", "QS", "YS"):
        series = hiring_series(df, DAY, freq)
        assert series.aktif.iloc[-1] == 2 and series.masuk.sum() == 3
    assert hiring_series(df, DAY, "MS").periode.iloc[-1] == "Des 2026"


def test_future_only(rec):
    df = data([dict(rec, joined="2026-12-29")])
    assert hiring_series(df, DAY, "MS").empty
    assert workforce(df, DAY)["retention"] is None


def test_agenda(rec):
    df = data(
        [
            dict(rec, contract="PKWT", joined="2026-10-01", contract_end="2026-12-26"),
            dict(rec, joined="2026-12-25"),
        ]
    )
    agenda = build_agenda(df, DAY, 30)
    assert agenda["contracts"]["Waktu"].iloc[0] == "5 hari lagi"
    assert agenda["starting"]["Waktu"].iloc[0] == "4 hari lagi"
    assert agenda["probation"].empty


def test_duplicate_calibration(rec):
    df = data(
        [
            rec,
            dict(rec, name="Muh. Fahri"),
            dict(rec, name="M. Fahri"),
            dict(rec, department="HR"),
            dict(rec, joined="2019-01-01"),
        ]
    )
    issues = find_quality_issues(df, DAY)
    ids = issues[issues.Jenis.eq("Nama identik")]["ID Karyawan"].tolist()
    assert ids == ["IT-000, IT-001, IT-002"]
    assert similar_employees(df, "M. Fahri")[0]["ratio"] == 1
    assert len(search_employees(df, "Fahri")[0]) == 5


def test_cache(store, rec, monkeypatch):
    import dashboard

    store.insert(rec)
    snap = Snapshot(store, DAY)
    original = dashboard.find_quality_issues
    calls = []

    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(dashboard, "find_quality_issues", counted)
    snap.overview(["HR", "IT"])
    snap.series(["IT", "HR"], "MS")
    snap.overview(["IT", "HR"])
    assert len(calls) == 1
    snap.overview(["IT"])
    assert len(calls) == 2
    store.update(rec["employee_id"], {"name": "Nama Lain"}, 1)
    assert Snapshot(store, DAY).key != snap.key
    assert Snapshot(store, DAY + timedelta(days=1)).key != Snapshot(store, DAY).key
