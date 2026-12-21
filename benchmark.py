"""Uji ulang 10.000 baris fiktif, tanpa browser dan tanpa menyentuh basis data pengguna."""

import platform
import random
from datetime import date, timedelta
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import pandas as pd

from analytics import build_insights, find_quality_issues, search_employees, similar_employees
from dashboard import Snapshot
from db import Store
from exchange import plan_import
from validation import DEPT_CODE, FIRST_NAMES, LAST_NAMES, POSITION_CATALOG

DAY = date(2026, 12, 21)


def sample():
    rng = random.Random(2026)
    rows = []
    for i in range(10000):
        name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        department = rng.choice(list(DEPT_CODE))
        joined = DAY - timedelta(days=rng.randrange(1, 3200))
        rows.append(
            [
                f"EMP-{i:05d}",
                name,
                department,
                rng.choice(POSITION_CATALOG[department]),
                joined.isoformat(),
                "Aktif",
            ]
        )
    return pd.DataFrame(
        rows, columns=["ID Karyawan", "Nama", "Departemen", "Jabatan", "Tanggal Masuk", "Status"]
    )


def measure(label, fn, reps=5):
    times = []
    for _ in range(reps):
        start = perf_counter()
        value = fn()
        times.append((perf_counter() - start) * 1000)
    print(f"{label:42s} {median(times):10.4f} ms  n={reps}")
    return value


def run():
    print(
        platform.python_version(),
        platform.system(),
        platform.machine(),
        "· median · seed 2026 · 10.000 baris",
    )
    with TemporaryDirectory() as folder:
        store = Store(Path(folder) / "benchmark.db", "benchmark", "admin")
        store.initialize()
        raw = sample()
        plan = measure("Validasi rencana impor", lambda: plan_import(raw, {}, today=DAY), 3)
        result = measure(
            "Tulis impor SQLite termasuk audit", lambda: store.apply_import(plan, store.version()), 1
        )
        assert result["inserted"] == 10000
        snapshot = measure("Baca SQLite dan perkaya data", lambda: Snapshot(store, DAY), 3)
        df = snapshot.df
        issues = measure("find_quality_issues", lambda: find_quality_issues(df, DAY))
        print("Temuan:", len(issues), " · Nama identik:", int(issues.Jenis.eq("Nama identik").sum()))
        measure("build_insights tanpa cache", lambda: build_insights(df, DAY))

        def cold():
            snapshot.cache.clear()
            return snapshot.overview(())

        measure("Ringkasan dashboard tanpa cache", cold)
        measure("Ringkasan dari cache sesi", lambda: snapshot.overview(()), 100)
        measure("Pencarian direktori 'Budi'", lambda: search_employees(df, "Budi"), 10)
        measure("Nama mirip di form (di luar jeda)", lambda: similar_employees(df, "Budi Santoso"), 10)


if __name__ == "__main__":
    run()
