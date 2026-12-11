import pytest
from pydantic import ValidationError

from app.config import Settings


def test_bootstrap_password_uses_the_documented_policy():
    with pytest.raises(ValidationError):
        Settings(initial_password="short")
    assert Settings(initial_password="correct horse battery").initial_password.get_secret_value() == "correct horse battery"


def test_existing_instance_does_not_require_bootstrap_password(monkeypatch, tmp_path):
    from app.auth_models import AuthStore

    database = tmp_path / "auth.sqlite3"
    store = AuthStore(str(database))
    with pytest.raises(RuntimeError, match="initial password"):
        store.initialize()
    store.initialize("correct horse battery")
    monkeypatch.delenv("INITIAL_PASSWORD", raising=False)
    assert Settings(_env_file=None).initial_password is None
    store.initialize()
    assert store.password_hash() is not None
