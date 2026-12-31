from flask import Response, flash, redirect, render_template, request, url_for
from flask_login import login_required

from app.crm.models import Channel, PermissionStatus, Person
from app.extensions import db
from app.privacy import privacy_bp, services
from app.privacy.forms import CheckForm, EraseForm, KeepForm, RequestForm, SettingsForm
from app.privacy.models import BlocklistEntry, ErasureReason, PrivacyRequest, RequestKind
from app.privacy.services import PrivacyError


@privacy_bp.before_request
@login_required
def _require_login():
    pass


def _back(person, anchor):
    return redirect(url_for("crm.person_detail", person_id=person.id, _anchor=anchor))


def _apply(form, action, done):
    """Run a service call and tell the user how it went."""
    if form is not None and not form.validate_on_submit():
        flash(" ".join(e for errors in form.errors.values() for e in errors), "error")
        return
    try:
        action()
        flash(done)
    except PrivacyError as error:
        flash(str(error), "error")


@privacy_bp.route("/", methods=["GET", "POST"])
def index():
    current = services.settings()
    form = SettingsForm(obj=current)
    if form.validate_on_submit():
        form.populate_obj(current)
        db.session.commit()
        flash("Saved.")
        return redirect(url_for("privacy.index"))
    return render_template(
        "privacy/index.html",
        form=form,
        check_form=CheckForm(formdata=None),
        entries=BlocklistEntry.query.order_by(BlocklistEntry.added_on.desc()).all(),
        found=None,
    )


@privacy_bp.route("/people/<int:person_id>/permission", methods=["POST"])
def permission(person_id):
    person = db.get_or_404(Person, person_id)
    channel = Channel.__members__.get(request.form.get("channel"))
    status = PermissionStatus.__members__.get(request.form.get("status"))
    if channel and status:
        basis = request.form.get("basis", "")[:255]
        _apply(
            None,
            lambda: services.set_permission(person, channel, status, basis),
            f"{channel.value}: {status.value.lower()}.",
        )
    return _back(person, "permissions")


@privacy_bp.route("/people/<int:person_id>/flag", methods=["POST"])
def flag(person_id):
    person = db.get_or_404(Person, person_id)
    reason = request.form.get("reason", "")[:255]
    _apply(None, lambda: services.flag(person, reason), "Flagged for review.")
    return _back(person, "review")


@privacy_bp.route("/people/<int:person_id>/keep", methods=["POST"])
def keep(person_id):
    person, form = db.get_or_404(Person, person_id), KeepForm()
    _apply(
        form,
        lambda: services.keep(person, form.reason.data, form.until.data),
        "Kept. They come up again on the date you chose.",
    )
    return _back(person, "review")


@privacy_bp.route("/people/<int:person_id>/requests", methods=["POST"])
def add_request(person_id):
    person, form = db.get_or_404(Person, person_id), RequestForm()
    _apply(
        form,
        lambda: services.open_request(person, RequestKind[form.kind.data], form.received_on.data),
        "Request recorded.",
    )
    return _back(person, "requests")


@privacy_bp.route("/requests/<int:request_id>/close", methods=["POST"])
def close_request(request_id):
    entry = db.get_or_404(PrivacyRequest, request_id)
    outcome = request.form.get("outcome", "")[:255]
    _apply(None, lambda: services.close_request(entry, outcome), "Request closed.")
    return _back(entry.person, "requests")


@privacy_bp.route("/people/<int:person_id>/copy.txt")
def data_copy(person_id):
    person = db.get_or_404(Person, person_id)
    return Response(
        services.data_copy(person),
        content_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=data-copy.txt"},
    )


@privacy_bp.route("/people/<int:person_id>/erase", methods=["GET", "POST"])
def erase(person_id):
    person, form = db.get_or_404(Person, person_id), EraseForm()
    if form.validate_on_submit():
        try:
            services.erase(
                person,
                ErasureReason[form.reason.data],
                blocklist=form.blocklist.data,
                with_organization=form.with_organization.data,
            )
            flash("The person was erased.")
            return redirect(url_for("core.today_view"))
        except PrivacyError as error:
            flash(str(error), "error")
    elif request.method == "GET":
        form.blocklist.data = services.suggest_blocklist(person)
    organization = person.organization
    return render_template(
        "privacy/erase.html",
        person=person,
        form=form,
        can_block=bool(person.email or services.normalize_phone(person.phone)),
        only_member=bool(organization and organization.people == [person]),
    )


@privacy_bp.route("/blocklist/check", methods=["POST"])
def blocklist_check():
    form = CheckForm()
    found = services.find_blocked(form.email.data, form.phone.data) or False
    return render_template(
        "privacy/index.html",
        form=SettingsForm(formdata=None, obj=services.settings()),
        check_form=form,
        entries=BlocklistEntry.query.order_by(BlocklistEntry.added_on.desc()).all(),
        found=found,
    )


@privacy_bp.route("/blocklist/<int:entry_id>/delete", methods=["POST"])
def blocklist_delete(entry_id):
    services.unblock(db.get_or_404(BlocklistEntry, entry_id))
    flash("The blocklist entry was deleted.")
    return redirect(url_for("privacy.index"))


@privacy_bp.route("/erase-returned", methods=["POST"])
def erase_returned():
    count = services.erase_returned()
    flash(f"Erased {count} {'person' if count == 1 else 'people'} again.")
    return redirect(url_for("core.today_view"))
