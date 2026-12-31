import pytest

from app import create_app
from config import PUBLIC_SECRET_KEYS, ProductionConfig, load_secret_key

UNUSABLE_KEYS = ["", "  ", *sorted(PUBLIC_SECRET_KEYS)]


@pytest.mark.parametrize("value", [None, *UNUSABLE_KEYS])
def test_production_refuses_missing_or_public_key(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("SECRET_KEY", raising=False)
    else:
        monkeypatch.setenv("SECRET_KEY", value)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app("production")


def test_production_uses_key_from_environment(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "a-real-key")
    # DATABASE_URL is read when config.py is imported, so set the value itself.
    monkeypatch.setattr(ProductionConfig, "SQLALCHEMY_DATABASE_URI", "sqlite://")
    assert create_app("production").config["SECRET_KEY"] == "a-real-key"


@pytest.mark.parametrize("value", UNUSABLE_KEYS)
def test_development_generates_and_reuses_private_key(monkeypatch, tmp_path, value):
    monkeypatch.setenv("SECRET_KEY", value)
    key = load_secret_key(tmp_path, generate=True)
    assert len(key) == 64
    assert load_secret_key(tmp_path, generate=True) == key
    assert [p.name for p in tmp_path.iterdir()] == ["secret_key"]


def test_generated_keys_differ_between_machines(monkeypatch, tmp_path):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert load_secret_key(tmp_path / "a", True) != load_secret_key(tmp_path / "b", True)


def test_environment_key_wins_over_generated_key(monkeypatch, tmp_path):
    (tmp_path / "secret_key").write_text("generated")
    monkeypatch.setenv("SECRET_KEY", "from-env")
    assert load_secret_key(tmp_path, generate=True) == "from-env"
