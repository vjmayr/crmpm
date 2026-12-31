import os

from flask import Flask

from app.extensions import csrf, db, login_manager, migrate
from config import config, key_from_file, load_secret_key

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def create_app(config_name="default", instance_path=None):
    app = Flask(
        __name__,
        instance_path=instance_path or os.path.join(PROJECT_ROOT, "instance"),
        template_folder=os.path.join(PROJECT_ROOT, "templates"),
    )
    app.config.from_object(config[config_name])
    os.makedirs(app.instance_path, exist_ok=True)

    if not app.config["SECRET_KEY"]:
        app.config["SECRET_KEY"] = load_secret_key(app.instance_path)
    if not app.config["BLOCKLIST_KEY"]:
        app.config["BLOCKLIST_KEY"] = key_from_file(
            os.path.join(app.instance_path, "blocklist_key")
        )

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    from app.core import core_bp
    from app.core.clock import today
    from app.core.commands import register_commands
    from app.crm import crm_bp
    from app.privacy import privacy_bp

    app.register_blueprint(core_bp)
    app.register_blueprint(crm_bp)
    app.register_blueprint(privacy_bp, url_prefix="/privacy")
    register_commands(app)

    app.jinja_env.globals["today"] = today
    app.jinja_env.filters["day"] = lambda d: d.strftime("%d %b %Y") if d else "—"

    return app
