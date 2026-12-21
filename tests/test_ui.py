from pathlib import Path
from secrets import token_urlsafe

import pytest
from streamlit.testing.v1 import AppTest

from access import login
from ui import id_card, plain

APP = Path(__file__).parents[1] / "employee_management.py"


def open_app():
    return AppTest.from_file(str(APP), default_timeout=15).run()


def sign_in(app, password, role="admin"):
    app.selectbox[0].set_value(role)
    app.text_input[0].set_value(password)
    return app.button[0].click().run()


@pytest.fixture
def credentials(monkeypatch, tmp_path):
    owner, reader = token_urlsafe(18), token_urlsafe(18)
    monkeypatch.setenv("EMP_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("EMP_ADMIN_PASSWORD", owner)
    monkeypatch.setenv("EMP_READER_PASSWORD", reader)
    return owner, reader


@pytest.fixture
def app(credentials, rec):
    store = login("admin", credentials[0])
    store.insert(rec)
    return sign_in(open_app(), credentials[0])


def clean(app):
    assert not app.exception and not app.error


def test_navigation(app):
    clean(app)
    for page in ("directory", "add", "analytics", "io", "history", "admin", "settings", "dashboard"):
        app.radio(key="nav").set_value(page).run()
        clean(app)
        if page in ("admin", "settings"):
            key = "service" if page == "admin" else "settings_page"
            for item in app.radio(key=key).options[1:]:
                app.radio(key=key).set_value(item).run()
                clean(app)
    app.radio(key="dash_freq").set_value("Tahunan").run()
    clean(app)


def test_roles(app, credentials):
    assert len(app.radio(key="nav").options) == 8
    app.button(key="sign_out").click().run()
    assert "_store" not in app.session_state
    sign_in(app, credentials[1], "pembaca")
    clean(app)
    assert len(app.radio(key="nav").options) == 4 and not app.session_state["_store"].admin
    assert all(b.label != "Mode admin" for b in app.button)
    assert not any("Pengaturan data" in s for s in app.radio(key="nav").options)
    app.radio(key="nav").set_value("directory").run()
    assert not any(b.label in {"Tambah karyawan", "Impor data"} for b in app.button)


def test_closed_without_config(monkeypatch, tmp_path):
    path = tmp_path / "empty.db"
    monkeypatch.delenv("EMP_ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("EMP_DB_PATH", str(path))
    monkeypatch.setenv("EMP_MODE", "sandbox")
    a = open_app()
    assert a.error and not a.button and not path.exists() and "_store" not in a.session_state


def test_wrong_password(credentials):
    a = sign_in(open_app(), "wrong")
    assert a.error and "_store" not in a.session_state and not a.radio


def test_colliding_passwords(credentials, monkeypatch):
    monkeypatch.setenv("EMP_READER_PASSWORD", credentials[0])
    assert open_app().error


def test_expiry(app):
    app.session_state["_last_seen"] = -99999
    app.run()
    assert "_store" not in app.session_state and "_snapshot" not in app.session_state
    assert app.button[0].label == "Masuk"


def test_shared_store(credentials, rec):
    db = login("admin", credentials[0])
    assert db.snapshot()[2].empty
    db.insert(rec)
    assert login("pembaca", credentials[1]).snapshot()[2].employee_id.tolist() == ["IT-001"]


def test_conflict(app):
    app.session_state["_store"].update("IT-001", {"position": "Engineer"}, 1)
    app.run()
    assert "sesi lain" in app.warning[0].value
    next(b for b in app.button if b.label == "Muat ulang data").click().run()
    clean(app)
    assert app.session_state["_snapshot"].df.set_index("employee_id").at["IT-001", "position"] == "Engineer"


def test_markup():
    value = "[klik](http://example.invalid)<img src=x>"
    assert "](" not in plain(value) and "http:" not in plain(value)
    assert "<img" not in id_card(dict(name=value))


def test_local_login_and_logout(credentials):
    a = sign_in(open_app(), credentials[0])
    clean(a)
    assert a.session_state["_snapshot"].df.empty
    next(b for b in a.button if b.label == "Keluar").click().run()
    clean(a)
    assert "_snapshot" not in a.session_state and "_store" not in a.session_state


def test_trash(app):
    app.session_state["_store"].archive({"IT-001": 1})
    app.run()
    next(b for b in app.button if b.label == "Muat ulang data").click().run()
    clean(app)
    assert app.session_state["_snapshot"].df.empty
    app.radio(key="nav").set_value("settings").run()
    app.radio(key="settings_page").set_value("Sampah").run()
    next(b for b in app.checkbox if "Pilih semua" in b.label).check().run()
    next(b for b in app.button if b.label == "Pulihkan").click().run()
    clean(app)
    assert len(app.session_state["_snapshot"].df) == 1
