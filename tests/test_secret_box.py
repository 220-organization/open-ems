"""Fernet secret box for admin-managed credentials."""

from app.secret_box import clear_secret_box_cache, decrypt_secret, encrypt_secret


def test_encrypt_decrypt_roundtrip(monkeypatch):
    monkeypatch.setattr("app.settings.OPEN_EMS_SECRET_KEY", "")
    monkeypatch.setattr("app.settings.OPEN_EMS_ADMIN_TOKEN", "test-admin-token")
    clear_secret_box_cache()
    token = encrypt_secret("@fey^76cbb")
    assert token != "@fey^76cbb"
    assert decrypt_secret(token) == "@fey^76cbb"
    clear_secret_box_cache()


def test_explicit_secret_key_overrides_admin_token(monkeypatch):
    monkeypatch.setattr("app.settings.OPEN_EMS_ADMIN_TOKEN", "token-a")
    monkeypatch.setattr("app.settings.OPEN_EMS_SECRET_KEY", "material-one")
    clear_secret_box_cache()
    enc = encrypt_secret("hello")
    clear_secret_box_cache()
    monkeypatch.setattr("app.settings.OPEN_EMS_SECRET_KEY", "material-two")
    clear_secret_box_cache()
    try:
        decrypt_secret(enc)
        raised = False
    except ValueError:
        raised = True
    assert raised is True
    monkeypatch.setattr("app.settings.OPEN_EMS_SECRET_KEY", "material-one")
    clear_secret_box_cache()
    assert decrypt_secret(enc) == "hello"
    clear_secret_box_cache()
