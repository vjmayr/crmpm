from urllib.parse import urlsplit

from flask import redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app.core import core_bp
from app.core.forms import LoginForm
from app.core.models import User
from app.crm.models import Campaign, Organization, Person
from app.privacy.overview import attention


def _local_path(target):
    """Only follow ?next= within this app, never to another site."""
    if not target or not target.startswith("/") or target.startswith(("//", "/\\")):
        return None
    parts = urlsplit(target)
    return target if not parts.netloc and not parts.scheme else None


@core_bp.route("/")
@login_required
def today_view():
    return render_template(
        "core/today.html",
        attention=attention(),
        counts={
            "People": Person.query.count(),
            "Organizations": Organization.query.count(),
            "Campaigns": Campaign.query.count(),
        },
    )


@core_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("core.today_view"))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        if user and user.check_password(form.password.data):
            login_user(user)
            return redirect(_local_path(request.args.get("next")) or url_for("core.today_view"))
        form.password.errors = ["Wrong email or password"]
    return render_template("core/login.html", form=form)


@core_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("core.login"))
