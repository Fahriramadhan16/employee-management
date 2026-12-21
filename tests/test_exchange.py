from datetime import date
from io import BytesIO

import pandas as pd
import pytest

from db import Conflict
from exchange import excel_bytes, export_frame, plan_import, read_upload, safe_export, template_bytes
from validation import FIELD_LABEL, REQUIRED


def test_import_abort(store, rec):
    frame = export_frame(pd.DataFrame([dict(rec, exited="", contract_end="")] * 2))
    plan = plan_import(frame, {})
    assert [p["state"] for p in plan] == ["new", "error"]
    with pytest.raises(ValueError):
        store.apply_import(plan, store.version(), on_error="abort")
    assert store.snapshot()[2].empty
    assert store.apply_import(plan, store.version())["inserted"] == 1
    before = store.version()
    frame.iloc[0, 0] = "IT-002"
    with pytest.raises(ValueError):
        store.apply_import(plan_import(frame, {}), before)
    assert len(store.snapshot()[2]) == 1 and store.version() == before


def test_template():
    stream = BytesIO(template_bytes(["IT", "HR"]))
    stream.name = "template.xlsx"
    plan = plan_import(read_upload(stream), {}, today=date(2026, 12, 21))
    assert all(p["state"] == "new" for p in plan)
    assert plan[1]["rec"]["contract_end"] == "2027-02-11"
    assert safe_export(pd.DataFrame({"x": ["=SUM(A1:A2)"]})).iloc[0, 0].startswith("'")


def test_old_csv_and_concurrent_import(store, rec):
    store.insert(dict(rec, contract="PKWT", contract_end="2028-01-01"))
    rev, master, raw = store.snapshot()
    frame = raw[REQUIRED].rename(columns=FIELD_LABEL)
    frame["Nama"] = "Fahri Ramadhan"
    stream = BytesIO(frame.to_csv(sep=";", index=False).encode())
    stream.name = "old.csv"
    plan = plan_import(read_upload(stream), {"IT-001": raw.iloc[0].to_dict()}, master)
    assert plan[0]["rec"]["contract_end"] == "2028-01-01"
    store.update("IT-001", {"name": "Rani"}, 1)
    with pytest.raises(Conflict):
        store.apply_import(plan, rev, "update")
    assert store.snapshot()[2].name.iloc[0] == "Rani"


def test_xlsx_round_trip(store, rec):
    store.insert(dict(rec, status="Nonaktif", exited="2021-11-01"))
    f = BytesIO(excel_bytes({"Data": export_frame(store.snapshot()[2])}))
    f.name = "data.xlsx"
    row = plan_import(read_upload(f), {})[0]
    assert row["state"] == "new" and row["rec"]["exited"] == "2021-11-01"


def test_maximum():
    frame = pd.DataFrame(index=range(10001), columns=[FIELD_LABEL[k] for k in REQUIRED])
    with pytest.raises(ValueError):
        plan_import(frame, {})
