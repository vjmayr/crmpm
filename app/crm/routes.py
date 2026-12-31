from flask import Response, flash, redirect, render_template, request, url_for
from flask_login import login_required
from sqlalchemy.orm import joinedload

from app.core.clock import today
from app.crm import crm_bp, csv_io
from app.crm.forms import CampaignForm, ContactForm, ImportForm, OrganizationForm, PersonForm
from app.crm.models import Campaign, Channel, Organization, PermissionStatus, Person, Source
from app.crm.services import (
    BlockedError,
    find_duplicate,
    log_contact,
    make_code,
    organization_by_name,
    save_person,
)
from app.extensions import db
from app.privacy.forms import KeepForm, RequestForm
from app.privacy.models import RequestKind
from app.privacy.overview import guidance
from app.privacy.services import flag_text, review_on, settings


@crm_bp.before_request
@login_required
def _require_login():
    pass


# --- People ----------------------------------------------------------------

VIEWS = {
    "": "Everyone",
    "flagged": "Flagged for review",
    "inform": "Not yet informed",
    "no_step": "No next step",
    **{f"may_{c.name}": f"May contact: {c.value}" for c in Channel},
}


def _filtered_people(view, search, campaign_id):
    channel = view.removeprefix("may_")
    query = (
        Person.contactable(Channel[channel])
        if view.startswith("may_") and channel in Channel.__members__
        else Person.query
    )
    if campaign_id:
        query = query.filter(Person.campaign_id == campaign_id)
    people = (
        query.options(joinedload(Person.organization), joinedload(Person.campaign))
        .order_by(Person.name)
        .all()
    )
    days = settings().prospect_review_days
    if view == "flagged":
        people = [p for p in people if flag_text(p, days)]
    elif view == "inform":
        people = [p for p in people if p.inform_by]
    elif view == "no_step":
        people = [p for p in people if not p.next_step_on and not p.do_not_contact]
    # In Python, because SQLite's own search ignores case only for ASCII letters.
    needle = search.casefold()
    if needle:
        people = [
            p
            for p in people
            if any(
                needle in field.casefold()
                for field in (p.name, p.email, p.organization.name if p.organization else "")
            )
        ]
    return [(p, flag_text(p, days)) for p in people]


@crm_bp.route("/people")
def person_list():
    view = request.args.get("view", "")
    search = request.args.get("q", "").strip()
    campaign_id = request.args.get("campaign", 0, type=int)
    # The browser's Back button needs the whole page, not only the table.
    partial = (
        "HX-Request" in request.headers and "HX-History-Restore-Request" not in request.headers
    )
    page = render_template(
        "crm/partials/_people_table.html" if partial else "crm/people.html",
        rows=_filtered_people(view, search, campaign_id),
        filtered=bool(view or search or campaign_id),
        view=view,
        views=VIEWS,
        search=search,
        campaign_id=campaign_id,
        campaigns=Campaign.query.order_by(Campaign.name).all(),
    )
    return page, {"Vary": "HX-Request"}


def _person_form(person):
    form = PersonForm(obj=person)
    form.load_choices()
    if request.method == "GET":
        if person:
            form.source.data = person.source.name
            form.organization_id.data = person.organization_id or 0
            form.campaign_id.data = person.campaign_id or 0
        else:
            form.organization_id.data = request.args.get("organization", 0, type=int)
            form.campaign_id.data = request.args.get("campaign", 0, type=int)
    return form


def _handle_person_form(person):
    form = _person_form(person)
    blocked = False
    if form.validate_on_submit():
        duplicate = find_duplicate(form.email.data, form.phone.data, exclude=person)
        if duplicate:
            form.email.errors = [f"{duplicate.name} already has this email or phone number."]
        else:
            target = person or Person()
            for field in ("name", "job_title", "email", "phone", "linkedin_url", "notes",
                          "source_detail", "obtained_on", "do_not_contact"):  # fmt: skip
                setattr(target, field, form[field].data)
            target.source = Source[form.source.data]
            target.campaign_id = form.campaign_id.data or None
            target.organization_id = form.organization_id.data or None
            with db.session.no_autoflush:
                name = form.new_organization.data
                if name:
                    target.organization = organization_by_name(name) or Organization(
                        name=name, code=make_code(name)
                    )
                try:
                    save_person(target, contacted_me=form.contacted_me.data)
                    return redirect(url_for("crm.person_detail", person_id=target.id))
                except BlockedError:
                    db.session.rollback()
                    blocked = True
    return render_template("crm/person_form.html", form=form, person=person, blocked=blocked)


@crm_bp.route("/people/new", methods=["GET", "POST"])
def person_new():
    return _handle_person_form(None)


@crm_bp.route("/people/<int:person_id>/edit", methods=["GET", "POST"])
def person_edit(person_id):
    return _handle_person_form(db.get_or_404(Person, person_id))


def _render_person(person, contact_form=None):
    days = settings().prospect_review_days
    if contact_form is None:
        contact_form = ContactForm(
            formdata=None, next_step=person.next_step, next_step_on=person.next_step_on
        )
    return render_template(
        "crm/person.html",
        person=person,
        steps=guidance(person),
        channels=[(c, person.permission(c), *person.may_contact(c)) for c in Channel],
        statuses=PermissionStatus,
        contact_form=contact_form,
        keep_form=KeepForm(formdata=None),
        request_form=RequestForm(formdata=None),
        flag=flag_text(person, days),
        review_on=review_on(person, days),
        erasure_kind=RequestKind.ERASURE,
    )


@crm_bp.route("/people/<int:person_id>")
def person_detail(person_id):
    return _render_person(db.get_or_404(Person, person_id))


@crm_bp.route("/people/<int:person_id>/contact", methods=["POST"])
def person_contact(person_id):
    person = db.get_or_404(Person, person_id)
    form = ContactForm()
    if not form.validate_on_submit():
        return _render_person(person, form)
    if form.note.data and not form.on.data:
        form.on.data = today()
    log_contact(
        person,
        form.on.data,
        Channel[form.channel.data] if form.channel.data else None,
        form.note.data,
        form.next_step.data,
        form.next_step_on.data,
        form.informed.data,
    )
    flash("Saved.")
    return redirect(url_for("crm.person_detail", person_id=person.id))


# --- Organizations ---------------------------------------------------------


@crm_bp.route("/organizations")
def organization_list():
    return render_template(
        "crm/organizations.html",
        organizations=Organization.query.order_by(Organization.name).all(),
    )


@crm_bp.route("/organizations/<int:organization_id>")
def organization_detail(organization_id):
    return render_template(
        "crm/organization.html", organization=db.get_or_404(Organization, organization_id)
    )


def _handle_organization_form(organization):
    form = OrganizationForm(obj=organization)
    if form.validate_on_submit():
        same_name = organization_by_name(form.name.data)
        code = form.code.data.upper() or (organization.code if organization else None)
        same_code = code and Organization.query.filter_by(code=code).first()
        if same_name and same_name is not organization:
            form.name.errors = ["There is already an organization with this name."]
        elif same_code and same_code is not organization:
            form.code.errors = [f"{same_code.name} already uses this code."]
        else:
            form.code.data = code or make_code(form.name.data)
            organization = organization or Organization()
            form.populate_obj(organization)
            db.session.add(organization)
            db.session.commit()
            return redirect(
                url_for("crm.organization_detail", organization_id=organization.id)
            )
    return render_template("crm/organization_form.html", form=form, organization=organization)


@crm_bp.route("/organizations/new", methods=["GET", "POST"])
def organization_new():
    return _handle_organization_form(None)


@crm_bp.route("/organizations/<int:organization_id>/edit", methods=["GET", "POST"])
def organization_edit(organization_id):
    return _handle_organization_form(db.get_or_404(Organization, organization_id))


@crm_bp.route("/organizations/<int:organization_id>/delete", methods=["POST"])
def organization_delete(organization_id):
    organization = db.get_or_404(Organization, organization_id)
    if organization.people:
        flash("Move or erase the people of this organization first.", "error")
        return redirect(url_for("crm.organization_detail", organization_id=organization.id))
    db.session.delete(organization)
    db.session.commit()
    flash(f"{organization.name} was deleted.")
    return redirect(url_for("crm.organization_list"))


# --- Campaigns -------------------------------------------------------------


@crm_bp.route("/campaigns")
def campaign_list():
    return render_template(
        "crm/campaigns.html",
        campaigns=Campaign.query.order_by(Campaign.starts_on.desc(), Campaign.name).all(),
    )


def _handle_campaign_form(campaign):
    form = CampaignForm(obj=campaign)
    if form.validate_on_submit():
        existing = Campaign.query.filter_by(name=form.name.data).first()
        if existing and existing is not campaign:
            form.name.errors = ["There is already a campaign with this name."]
        else:
            campaign = campaign or Campaign()
            form.populate_obj(campaign)
            db.session.add(campaign)
            db.session.commit()
            return redirect(url_for("crm.campaign_list"))
    return render_template("crm/campaign_form.html", form=form, campaign=campaign)


@crm_bp.route("/campaigns/new", methods=["GET", "POST"])
def campaign_new():
    return _handle_campaign_form(None)


@crm_bp.route("/campaigns/<int:campaign_id>/edit", methods=["GET", "POST"])
def campaign_edit(campaign_id):
    return _handle_campaign_form(db.get_or_404(Campaign, campaign_id))


@crm_bp.route("/campaigns/<int:campaign_id>/delete", methods=["POST"])
def campaign_delete(campaign_id):
    """People stay; they only lose the link to the campaign."""
    campaign = db.get_or_404(Campaign, campaign_id)
    db.session.delete(campaign)
    db.session.commit()
    flash(f"{campaign.name} was deleted. Its people are still here.")
    return redirect(url_for("crm.campaign_list"))


# --- Import and export -----------------------------------------------------


@crm_bp.route("/files")
def files():
    return render_template("crm/files.html")


@crm_bp.route("/files/<any(people, organizations):kind>.csv")
def export(kind):
    data = csv_io.export_people() if kind == "people" else csv_io.export_organizations()
    return Response(
        data,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={kind}-{today()}.csv"},
    )


@crm_bp.route("/files/import/<any(people, organizations):kind>", methods=["GET", "POST"])
def import_file(kind):
    people = kind == "people"
    form = ImportForm()
    form.load_choices()
    if not people:
        del form.source, form.source_detail, form.obtained_on, form.campaign_id
    preview, content = None, form.content.data or ""
    if form.is_submitted():
        upload = form.file.data
        try:
            if upload:
                content = csv_io.decode(upload.read())
            if not content:
                form.file.errors = ["Choose a CSV file."]
            elif form.validate():
                if request.form.get("confirm") and not upload:
                    if people:
                        count = csv_io.import_people(
                            content,
                            Source[form.source.data],
                            form.source_detail.data,
                            form.obtained_on.data,
                            db.session.get(Campaign, form.campaign_id.data),
                        )
                    else:
                        count = csv_io.import_organizations(content)
                    flash(f"Added {count} {'people' if people else 'organizations'}.")
                    return redirect(url_for(f"crm.{'person' if people else 'organization'}_list"))
                preview = (
                    csv_io.preview_people(content)
                    if people
                    else csv_io.preview_organizations(content)
                )
        except csv_io.CsvError as error:
            form.file.errors = [str(error)]
    return render_template(
        "crm/import.html", form=form, kind=kind, preview=preview, content=content
    )
