from flask_wtf import FlaskForm
from flask_wtf.file import FileField
from wtforms import BooleanField, DateField, SelectField, StringField, TextAreaField
from wtforms.validators import DataRequired, Length, Optional, Regexp, URL, ValidationError

from app.core.clock import today
from app.core.forms import EMAIL_REGEX
from app.crm.models import Campaign, Channel, Organization, Source


def strip(value):
    return value.strip() if value else ""


def not_future(_form, field):
    if field.data and field.data > today():
        raise ValidationError("This date can't be in the future.")


def enum_choices(enum_class, blank=None):
    choices = [(e.name, e.value) for e in enum_class]
    return [("", blank)] + choices if blank else choices


def text(label, maximum=255, *validators):
    return StringField(label, filters=[strip], validators=[*validators, Length(max=maximum)])


class SourceFields:
    source = SelectField("Where did you get their details?", validators=[DataRequired()])
    source_detail = text("Details of the source")
    obtained_on = DateField(
        "When did you get them?", default=today, validators=[DataRequired(), not_future]
    )
    campaign_id = SelectField("Campaign (optional)", coerce=int)

    def load_choices(self):
        self.source.choices = enum_choices(Source, "Choose…")
        self.campaign_id.choices = [(0, "None")] + [
            (c.id, c.name) for c in Campaign.query.order_by(Campaign.name)
        ]


class PersonForm(SourceFields, FlaskForm):
    name = text("Name", 255, DataRequired())
    job_title = text("Role")
    email = text("Email", 255, Optional(), Regexp(EMAIL_REGEX, message="Not a valid email."))
    phone = text("Phone", 50)
    linkedin_url = text("LinkedIn address", 255, Optional(), URL(message="Not a valid address."))
    organization_id = SelectField("Organization (optional)", coerce=int)
    new_organization = text("Or add a new organization")
    do_not_contact = BooleanField("Do not contact this person")
    notes = TextAreaField("Notes", filters=[strip])
    contacted_me = BooleanField("They contacted me themselves, so add them anyway")

    def load_choices(self):
        super().load_choices()
        self.organization_id.choices = [(0, "None")] + [
            (o.id, o.name) for o in Organization.query.order_by(Organization.name)
        ]


class OrganizationForm(FlaskForm):
    name = text("Name", 255, DataRequired())
    code = text("Short code for CSV files (leave empty to create one)", 20)
    website = text("Website", 255, Optional(), URL(message="Not a valid address."))
    address = TextAreaField("Address", filters=[strip])
    notes = TextAreaField("Notes", filters=[strip])


class CampaignForm(FlaskForm):
    name = text("Name", 255, DataRequired())
    goal = TextAreaField("Goal", filters=[strip])
    starts_on = DateField("Start", validators=[Optional()])
    ends_on = DateField("End", validators=[Optional()])

    def validate_ends_on(self, field):
        if field.data and self.starts_on.data and field.data < self.starts_on.data:
            raise ValidationError("The end is before the start.")


class ContactForm(FlaskForm):
    on = DateField("Date of contact", validators=[Optional(), not_future])
    channel = SelectField("How", choices=enum_choices(Channel, "Other"))
    note = TextAreaField("What happened?", filters=[strip])
    informed = BooleanField("I told them how I use their data (privacy notice)")
    next_step = text("Next step")
    next_step_on = DateField("On", validators=[Optional()])

    def validate_next_step(self, field):
        if self.next_step_on.data and not field.data:
            raise ValidationError("Describe the next step.")

    # Optional() ends the checks on an empty date, so this can't be validate_next_step_on().
    def validate(self, extra_validators=None):
        valid = super().validate(extra_validators)
        if self.next_step.data and not self.next_step_on.data and not self.next_step_on.errors:
            self.next_step_on.errors = ["Choose a date for the next step."]
            valid = False
        return valid


class ImportForm(SourceFields, FlaskForm):
    """`content` carries the file from the preview to the confirmation."""

    file = FileField("CSV file")
    content = TextAreaField()
