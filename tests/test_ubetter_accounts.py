"""Ubetter multi-tenant account config (cabinettest + dedicated 220km + index + DB)."""

from app.ubetter_account_store import UbetterAccountSnapshot
from app.ubetter_api import configured_ubetter_accounts, ubetter_configured, ubetter_missing_env_names


def _clear_db_snapshot(monkeypatch):
    monkeypatch.setattr(
        "app.ubetter_account_store.get_ubetter_account_snapshot",
        lambda: [],
    )


def test_configured_accounts_include_220km_when_password_set(monkeypatch):
    _clear_db_snapshot(monkeypatch)
    monkeypatch.setattr("app.settings.UBETTER_ENABLED", True)
    monkeypatch.setattr("app.settings.UBETTER_PASSWORD", "")
    monkeypatch.setattr("app.settings.UBETTER_220KM_PASSWORD", "secret-220km")
    monkeypatch.setattr("app.settings.UBETTER_USERNAME", "cabinettest")
    monkeypatch.setattr("app.settings.UBETTER_TENANT_USERNAME", "cabinettest")
    monkeypatch.setattr("app.settings.UBETTER_220KM_USERNAME", "220km")
    monkeypatch.setattr("app.settings.UBETTER_220KM_TENANT_USERNAME", "220km")
    monkeypatch.setattr("app.settings.UBETTER_INDEX_PASSWORD", "")
    monkeypatch.setattr("app.settings.UBETTER_BASE_URL", "https://eur.ubetter.com.cn/ems-open-api")

    accounts = configured_ubetter_accounts()
    assert ubetter_configured() is True
    assert [a.key for a in accounts] == ["220km"]
    assert accounts[0].username == "220km"
    assert accounts[0].password == "secret-220km"
    assert ubetter_missing_env_names() == []


def test_configured_accounts_parallel_when_both_passwords_set(monkeypatch):
    _clear_db_snapshot(monkeypatch)
    monkeypatch.setattr("app.settings.UBETTER_ENABLED", True)
    monkeypatch.setattr("app.settings.UBETTER_PASSWORD", "secret-lab")
    monkeypatch.setattr("app.settings.UBETTER_220KM_PASSWORD", "secret-220km")
    monkeypatch.setattr("app.settings.UBETTER_USERNAME", "cabinettest")
    monkeypatch.setattr("app.settings.UBETTER_TENANT_USERNAME", "cabinettest")
    monkeypatch.setattr("app.settings.UBETTER_220KM_USERNAME", "220km")
    monkeypatch.setattr("app.settings.UBETTER_220KM_TENANT_USERNAME", "220km")
    monkeypatch.setattr("app.settings.UBETTER_INDEX_PASSWORD", "")
    monkeypatch.setattr("app.settings.UBETTER_BASE_URL", "https://eur.ubetter.com.cn/ems-open-api")

    accounts = configured_ubetter_accounts()
    assert [a.key for a in accounts] == ["default", "220km"]
    assert accounts[0].username == "cabinettest"
    assert accounts[1].username == "220km"


def test_not_configured_when_no_passwords(monkeypatch):
    _clear_db_snapshot(monkeypatch)
    monkeypatch.setattr("app.settings.UBETTER_ENABLED", True)
    monkeypatch.setattr("app.settings.UBETTER_PASSWORD", "")
    monkeypatch.setattr("app.settings.UBETTER_220KM_PASSWORD", "")
    monkeypatch.setattr("app.settings.UBETTER_INDEX_PASSWORD", "")
    assert ubetter_configured() is False
    missing = ubetter_missing_env_names()
    assert any(
        "UBETTER_PASSWORD or UBETTER_220KM_PASSWORD or UBETTER_INDEX_PASSWORD" in m
        for m in missing
    )


def test_configured_accounts_include_index_when_password_set(monkeypatch):
    _clear_db_snapshot(monkeypatch)
    monkeypatch.setattr("app.settings.UBETTER_ENABLED", True)
    monkeypatch.setattr("app.settings.UBETTER_PASSWORD", "")
    monkeypatch.setattr("app.settings.UBETTER_220KM_PASSWORD", "")
    monkeypatch.setattr("app.settings.UBETTER_INDEX_PASSWORD", "secret-index")
    monkeypatch.setattr("app.settings.UBETTER_INDEX_USERNAME", "index")
    monkeypatch.setattr("app.settings.UBETTER_INDEX_TENANT_USERNAME", "index")
    monkeypatch.setattr("app.settings.UBETTER_BASE_URL", "https://eur.ubetter.com.cn/ems-open-api")

    accounts = configured_ubetter_accounts()
    assert [a.key for a in accounts] == ["index"]
    assert accounts[0].username == "index"
    assert accounts[0].tenant_username == "index"
    assert accounts[0].password == "secret-index"


def test_db_account_overrides_env_same_key(monkeypatch):
    monkeypatch.setattr("app.settings.UBETTER_ENABLED", True)
    monkeypatch.setattr("app.settings.UBETTER_PASSWORD", "")
    monkeypatch.setattr("app.settings.UBETTER_220KM_PASSWORD", "")
    monkeypatch.setattr("app.settings.UBETTER_INDEX_PASSWORD", "env-index")
    monkeypatch.setattr("app.settings.UBETTER_INDEX_USERNAME", "index")
    monkeypatch.setattr("app.settings.UBETTER_INDEX_TENANT_USERNAME", "index")
    monkeypatch.setattr("app.settings.UBETTER_BASE_URL", "https://eur.ubetter.com.cn/ems-open-api")
    monkeypatch.setattr(
        "app.ubetter_account_store.get_ubetter_account_snapshot",
        lambda: [
            UbetterAccountSnapshot(
                id=1,
                key="index",
                username="index",
                tenant_username="index",
                password="db-index",
                base_url="https://eur.ubetter.com.cn/ems-open-api",
                enabled=True,
            )
        ],
    )
    accounts = configured_ubetter_accounts()
    assert [a.key for a in accounts] == ["index"]
    assert accounts[0].password == "db-index"


def test_disabled_db_account_skipped(monkeypatch):
    monkeypatch.setattr("app.settings.UBETTER_ENABLED", True)
    monkeypatch.setattr("app.settings.UBETTER_PASSWORD", "")
    monkeypatch.setattr("app.settings.UBETTER_220KM_PASSWORD", "")
    monkeypatch.setattr("app.settings.UBETTER_INDEX_PASSWORD", "")
    monkeypatch.setattr(
        "app.ubetter_account_store.get_ubetter_account_snapshot",
        lambda: [
            UbetterAccountSnapshot(
                id=2,
                key="index",
                username="index",
                tenant_username="index",
                password="db-index",
                base_url="https://eur.ubetter.com.cn/ems-open-api",
                enabled=False,
            )
        ],
    )
    assert configured_ubetter_accounts() == []
    assert ubetter_configured() is False
