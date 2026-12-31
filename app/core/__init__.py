from flask import Blueprint

core_bp = Blueprint("core", __name__)

from app.core import models, routes  # noqa: E402,F401
