import enum

from app.core.clock import add_month, today
from app.crm.models import enum_column
from app.extensions import db


class RequestKind(enum.Enum):
    ACCESS = "Wants a copy of their data"
    ERASURE = "Wants to be erased"
    OBJECTION = "Objects to being contacted"
    CORRECTION = "Wants data corrected"


class ErasureReason(enum.Enum):
    NOT_NEEDED = "The data is no longer needed"
    REQUESTED = "The person asked for erasure"
    OBJECTED = "The person objected to the use of their data"
    UNLAWFUL = "The data should not have been collected"


class PrivacySettings(db.Model):
    """One row, id 1."""

    __tablename__ = "privacy_settings"

    id = db.Column(db.Integer, primary_key=True)
    prospect_review_days = db.Column(db.Integer, nullable=False, default=180)


class PrivacyRequest(db.Model):
    __tablename__ = "privacy_requests"

    id = db.Column(db.Integer, primary_key=True)
    person_id = db.Column(db.ForeignKey("people.id"), nullable=False, index=True)
    kind = enum_column(RequestKind, nullable=False)
    received_on = db.Column(db.Date, nullable=False, default=today)
    closed_on = db.Column(db.Date)
    outcome = db.Column(db.String(255), nullable=False, default="")

    person = db.relationship("Person", back_populates="requests")

    @property
    def due_on(self):
        return add_month(self.received_on)


class BlocklistEntry(db.Model):
    """No name and no readable contact data: only keyed hashes."""

    __tablename__ = "blocklist"

    id = db.Column(db.Integer, primary_key=True)
    person_uid = db.Column(db.String(32), unique=True, nullable=False)
    email_hash = db.Column(db.String(64), index=True)
    phone_hash = db.Column(db.String(64), index=True)
    reason = enum_column(ErasureReason, nullable=False)
    added_on = db.Column(db.Date, nullable=False, default=today)
