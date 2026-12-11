import pytest
from pydantic import ValidationError

from app.config import Settings


def test_bootstrap_password_uses_the_documented_policy():
    with pytest.raises(ValidationError):
        Settings(initial_password="short")
    assert Settings(initial_password="correct horse battery").initial_password.get_secret_value() == "correct horse battery"
