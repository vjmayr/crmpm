from flask import Blueprint

privacy_bp = Blueprint("privacy", __name__)

from app.privacy import models, routes  # noqa: E402,F401
