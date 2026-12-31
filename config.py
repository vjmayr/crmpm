import os
import secrets
import tempfile

from sqlalchemy.pool import StaticPool

basedir = os.path.abspath(os.path.dirname(__file__))


# Values published in this repository's history: never usable as a real key.
PUBLIC_SECRET_KEYS = {"dev-secret-key-change-in-production", "change-me"}


class Config:
    # Resolved by load_secret_key() in create_app(), unless a subclass sets it.
    SECRET_KEY = None
    GENERATE_SECRET_KEY = False
    SQLALCHEMY_TRACK_MODIFICATIONS = False


class DevelopmentConfig(Config):
    DEBUG = True
    GENERATE_SECRET_KEY = True
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{os.path.join(basedir, 'instance', 'dev.db')}"
    )


class TestingConfig(Config):
    TESTING = True
    SECRET_KEY = "testing-only"
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {
        "poolclass": StaticPool,
        "connect_args": {"check_same_thread": False},
    }


class ProductionConfig(Config):
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL")


config = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}


def load_secret_key(instance_path, generate):
    """Return SECRET_KEY from the environment, else a per-machine generated key.

    The generated key is kept in the git-ignored instance folder so logins
    survive restarts. Without `generate` (production), a missing or publicly
    known key is an error.
    """
    key = os.environ.get("SECRET_KEY", "").strip()
    if key and key not in PUBLIC_SECRET_KEYS:
        return key

    if not generate:
        raise RuntimeError(
            "SECRET_KEY is missing or is a publicly known placeholder. Create one with "
            "`python -c \"import secrets; print(secrets.token_hex(32))\"` "
            "and set it as SECRET_KEY in the environment or in .env."
        )

    path = os.path.join(instance_path, "secret_key")
    try:
        with open(path, encoding="ascii") as f:
            key = f.read().strip()
    except FileNotFoundError:
        key = ""
    if not key:
        key = secrets.token_hex(32)
        # mkstemp creates the file readable by its owner only; the rename
        # means a crash can't leave a half-written key behind.
        fd, tmp_path = tempfile.mkstemp(dir=instance_path)
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(key)
        os.replace(tmp_path, path)
    return key
