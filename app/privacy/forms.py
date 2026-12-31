from flask_wtf import FlaskForm
from wtforms import BooleanField, DateField, IntegerField, SelectField, StringField
from wtforms.validators import DataRequired, InputRequired, Length, NumberRange

from app.core.clock import today
from app.crm.forms import enum_choices, not_future, text
from app.privacy.models import ErasureReason, RequestKind


class KeepForm(FlaskForm):
    reason = text("Why do you still need their data?", 255, DataRequired())
    until = DateField("Review again on", validators=[DataRequired()])


class RequestForm(FlaskForm):
    kind = SelectField("What do they want?", choices=enum_choices(RequestKind))
    received_on = DateField("Received on", default=today, validators=[DataRequired(), not_future])


class EraseForm(FlaskForm):
    reason = SelectField(
        "Reason", choices=enum_choices(ErasureReason, "Choose…"), validators=[DataRequired()]
    )
    blocklist = BooleanField("Add to the blocklist")
    with_organization = BooleanField("Erase the organization too")


class SettingsForm(FlaskForm):
    prospect_review_days = IntegerField(
        "Flag a person after this many days without activity",
        validators=[InputRequired(), NumberRange(min=1, max=3650)],
    )


class CheckForm(FlaskForm):
    email = StringField("Email", validators=[Length(max=255)])
    phone = StringField("Phone", validators=[Length(max=50)])
