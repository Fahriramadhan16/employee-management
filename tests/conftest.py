import pytest

from db import Store


@pytest.fixture
def store(tmp_path):
    instance = Store(tmp_path / "test.db", "Fahri", "admin")
    instance.initialize()
    return instance


@pytest.fixture
def rec():
    return dict(
        employee_id="IT-001",
        name="Muhammad Fahri",
        department="IT",
        position="Programmer",
        joined="2018-01-01",
        status="Aktif",
        contract="PKWTT",
    )
