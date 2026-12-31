import enum
import uuid

from app.core.clock import add_month, today, utcnow
from app.extensions import db


def enum_column(enum_class, **kwargs):
    return db.Column(db.Enum(enum_class, native_enum=False, length=20), **kwargs)


class Source(enum.Enum):
    DIRECT = "They gave it to me themselves"
    REFERRAL = "Referral"
    LINKEDIN = "LinkedIn"
    EVENT = "Event list or attendee list"
    WEBSITE = "Public website"
    OTHER = "Other"


class Channel(enum.Enum):
    EMAIL = "Email"
    PHONE = "Phone"
    LINKEDIN = "LinkedIn"
    POST = "Post"


class PermissionStatus(enum.Enum):
    UNKNOWN = "Not recorded"
    ALLOWED = "Allowed"
    OBJECTED = "Objected"


class Organization(db.Model):
    __tablename__ = "organizations"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False)
    name = db.Column(db.String(255), unique=True, nullable=False)
    address = db.Column(db.Text, nullable=False, default="")
    website = db.Column(db.String(255), nullable=False, default="")
    notes = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    people = db.relationship("Person", back_populates="organization", order_by="Person.name")


class Campaign(db.Model):
    __tablename__ = "campaigns"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), unique=True, nullable=False)
    goal = db.Column(db.Text, nullable=False, default="")
    starts_on = db.Column(db.Date)
    ends_on = db.Column(db.Date)

    people = db.relationship("Person", back_populates="campaign", order_by="Person.name")


class Person(db.Model):
    __tablename__ = "people"

    id = db.Column(db.Integer, primary_key=True)
    # Never reused, unlike `id`: the erasure log refers to it after the row is gone.
    uid = db.Column(
        db.String(32), unique=True, nullable=False, default=lambda: uuid.uuid4().hex
    )
    name = db.Column(db.String(255), nullable=False)
    job_title = db.Column(db.String(255), nullable=False, default="")
    email = db.Column(db.String(255), nullable=False, default="", index=True)
    phone = db.Column(db.String(50), nullable=False, default="")
    linkedin_url = db.Column(db.String(255), nullable=False, default="")
    notes = db.Column(db.Text, nullable=False, default="")
    organization_id = db.Column(db.ForeignKey("organizations.id"), index=True)
    campaign_id = db.Column(db.ForeignKey("campaigns.id"), index=True)

    # Where the data came from, and when the person was told about its use.
    source = enum_column(Source, nullable=False)
    source_detail = db.Column(db.String(255), nullable=False, default="")
    obtained_on = db.Column(db.Date, nullable=False, default=today)
    informed_on = db.Column(db.Date)

    do_not_contact = db.Column(db.Boolean, nullable=False, default=False)
    last_contact_on = db.Column(db.Date)
    next_step = db.Column(db.String(255), nullable=False, default="")
    next_step_on = db.Column(db.Date)

    # Review state is changed only by app/privacy/services.py.
    flagged_on = db.Column(db.Date)
    flag_reason = db.Column(db.String(255), nullable=False, default="")
    keep_reason = db.Column(db.String(255), nullable=False, default="")
    keep_until = db.Column(db.Date)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    organization = db.relationship("Organization", back_populates="people")
    campaign = db.relationship("Campaign", back_populates="people")
    permissions = db.relationship(
        "Permission", back_populates="person", cascade="all, delete-orphan"
    )
    requests = db.relationship(
        "PrivacyRequest",
        back_populates="person",
        cascade="all, delete-orphan",
        order_by="PrivacyRequest.received_on",
    )

    def permission(self, channel):
        return next((p for p in self.permissions if p.channel == channel), None)

    def may_contact(self, channel):
        """(allowed?, why) for advertising on this channel. Same rule as contactable()."""
        if self.do_not_contact:
            return False, "Marked “do not contact”"
        entry = self.permission(channel)
        if entry and entry.status is PermissionStatus.OBJECTED:
            return False, f"Objected on {entry.recorded_on:%d %b %Y}"
        if entry and entry.status is PermissionStatus.ALLOWED:
            return True, entry.basis
        if channel is Channel.POST:
            return True, "Letters are allowed unless the person objects"
        if channel is Channel.PHONE:
            return False, "Needs consent or a concrete reason to expect interest"
        return False, "Needs prior consent, also between businesses"

    @classmethod
    def contactable(cls, channel):
        """The only query for lists of people who may be contacted on a channel."""
        recorded = lambda status: cls.permissions.any(  # noqa: E731
            db.and_(Permission.channel == channel, Permission.status == status)
        )
        allowed = (
            ~recorded(PermissionStatus.OBJECTED)
            if channel is Channel.POST
            else recorded(PermissionStatus.ALLOWED)
        )
        return cls.query.filter(cls.do_not_contact.is_(False), allowed)

    @property
    def inform_by(self):
        """Last day to tell the person how their data is used; None once done."""
        if self.informed_on:
            return None
        deadline = (
            self.obtained_on if self.source is Source.DIRECT else add_month(self.obtained_on)
        )
        return min(deadline, self.last_contact_on) if self.last_contact_on else deadline


class Permission(db.Model):
    __tablename__ = "permissions"
    __table_args__ = (db.UniqueConstraint("person_id", "channel"),)

    id = db.Column(db.Integer, primary_key=True)
    person_id = db.Column(db.ForeignKey("people.id"), nullable=False)
    channel = enum_column(Channel, nullable=False)
    status = enum_column(PermissionStatus, nullable=False)
    basis = db.Column(db.String(255), nullable=False, default="")
    recorded_on = db.Column(db.Date, nullable=False, default=today)

    person = db.relationship("Person", back_populates="permissions")
