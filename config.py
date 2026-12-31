import os
import secrets
import tempfile

from sqlalchemy.pool import StaticPool

basedir = os.path.abspath(os.path.dirname(__file__))

# Values published in this repository's history: never usable as a real key.
PUBLIC_SECRET_KEYS = {"dev-secret-key-change-in-production", "change-me"}


class Config:
    # Both keys are resolved in create_app(), unless a subclass sets them.
    SECRET_KEY = None
    BLOCKLIST_KEY = None
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # "crm.db" is new on purpose: the old app's instance/dev.db stays untouched.
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "CRM_DATABASE_URL", f"sqlite:///{os.path.join(basedir, 'instance', 'crm.db')}"
    )
    SESSION_COOKIE_SAMESITE = "Lax"
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
    MAX_FORM_MEMORY_SIZE = 5 * 1024 * 1024


class TestingConfig(Config):
    TESTING = True
    SECRET_KEY = "testing-only"
    BLOCKLIST_KEY = "testing-only"
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {
        "poolclass": StaticPool,
        "connect_args": {"check_same_thread": False},
    }


config = {"default": Config, "testing": TestingConfig}


def key_from_file(path):
    """Return the random key kept at `path`, creating it on first use."""
    try:
        with open(path, encoding="ascii") as f:
            key = f.read().strip()
    except FileNotFoundError:
        key = ""
    if not key:
        key = secrets.token_hex(32)
        # mkstemp creates the file readable by its owner only; the rename
        # means a crash can't leave a half-written key behind.
        fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(path))
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(key)
        os.replace(tmp_path, path)
    return key


def load_secret_key(instance_path):
    key = os.environ.get("SECRET_KEY", "").strip()
    if key and key not in PUBLIC_SECRET_KEYS:
        return key
    return key_from_file(os.path.join(instance_path, "secret_key"))
