from datetime import datetime, timezone
from uuid import uuid4

from flask_login import UserMixin

from extensions import db


def utc_now():
    return datetime.now(timezone.utc)


def new_public_id() -> str:
    return str(uuid4())


class Usuario(UserMixin, db.Model):
    __tablename__ = "usuarios"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(200), unique=True, nullable=False)
    senha = db.Column(db.String(255), nullable=True)
    nome = db.Column(db.String(200), nullable=True)
    google_id = db.Column(db.String(255), unique=True, nullable=True)
    picture_url = db.Column(db.String(500), nullable=True)
    plano = db.Column(db.String(20), nullable=False, default="free")
    pro_until = db.Column(db.DateTime(timezone=True), nullable=True)
    is_admin = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())


class AccountDevice(db.Model):
    __tablename__ = "account_devices"

    id = db.Column(db.String(36), primary_key=True, default=new_public_id)
    user_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=False, index=True)
    label = db.Column(db.String(80), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    last_seen_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)


class Team(db.Model):
    __tablename__ = "teams"

    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=False, unique=True)
    seats = db.Column(db.Integer, nullable=False)
    paid_until = db.Column(db.DateTime(timezone=True), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    owner = db.relationship("Usuario")
    members = db.relationship(
        "TeamMember",
        back_populates="team",
        order_by="TeamMember.invited_at",
    )


class TeamMember(db.Model):
    __tablename__ = "team_members"
    __table_args__ = (db.UniqueConstraint("team_id", "email", name="uq_team_members_team_email"),)

    id = db.Column(db.String(36), primary_key=True, default=new_public_id)
    team_id = db.Column(db.Integer, db.ForeignKey("teams.id"), nullable=False, index=True)
    email = db.Column(db.String(200), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=True, unique=True)
    invited_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    accepted_at = db.Column(db.DateTime(timezone=True), nullable=True)

    team = db.relationship("Team", back_populates="members")


class DailyUsage(db.Model):
    __tablename__ = "daily_usages"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer, db.ForeignKey("usuarios.id"), nullable=True, index=True
    )

    session_id = db.Column(db.String(255), nullable=True, index=True)
    network_key = db.Column(db.String(64), nullable=True, index=True)
    usage_date = db.Column(db.Date, nullable=False)
    window_started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    usage_count = db.Column(db.Integer, nullable=False, default=0)

    user = db.relationship("Usuario", backref=db.backref("daily_usages", lazy=True))


class ConversionJob(db.Model):
    __tablename__ = "conversion_jobs"

    id = db.Column(db.String(36), primary_key=True)

    user_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=True)
    session_id = db.Column(db.String(255), nullable=True)
    device_id = db.Column(db.String(36), nullable=True)

    tool_name = db.Column(db.String(100), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="queued")

    original_filename = db.Column(db.String(255), nullable=False)
    output_filename = db.Column(db.String(255), nullable=False)
    input_path = db.Column(db.String(500), nullable=False)
    output_path = db.Column(db.String(500), nullable=False)
    options = db.Column(db.JSON, nullable=False, default=dict)
    error_message = db.Column(db.Text, nullable=True)
    attempts = db.Column(db.Integer, nullable=False, default=0, server_default="0")

    created_at = db.Column(db.DateTime(timezone=True), default=utc_now)
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=True)

    user = db.relationship("Usuario", backref=db.backref("conversion_jobs", lazy=True))


class ConversionAuditLog(db.Model):
    __tablename__ = "conversion_audit_logs"
    __table_args__ = (
        db.UniqueConstraint("job_id"),
        db.Index("ix_conversion_audit_logs_job_id", "job_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(db.String(36), nullable=False)

    user_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=True)
    session_id = db.Column(db.String(255), nullable=True)

    tool_name = db.Column(db.String(100), nullable=False)
    status = db.Column(db.String(20), nullable=False)

    created_at = db.Column(db.DateTime(timezone=True), default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now)

    user = db.relationship(
        "Usuario", backref=db.backref("conversion_audit_logs", lazy=True)
    )


class BillingCheckout(db.Model):
    __tablename__ = "billing_checkouts"

    id = db.Column(db.String(36), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=False, index=True)
    billing_cycle = db.Column(db.String(20), nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    team_seats = db.Column(db.Integer, nullable=True)
    team_seconds = db.Column(db.BigInteger, nullable=True)
    adds_seats = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    user = db.relationship("Usuario", backref=db.backref("billing_checkouts", lazy=True))


class BillingPayment(db.Model):
    __tablename__ = "billing_payments"

    id = db.Column(db.Integer, primary_key=True)
    provider_payment_id = db.Column(db.String(40), nullable=False, unique=True)
    checkout_id = db.Column(db.String(36), db.ForeignKey("billing_checkouts.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=False, index=True)
    status = db.Column(db.String(30), nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    approved_at = db.Column(db.DateTime(timezone=True), nullable=False)
    period_start = db.Column(db.DateTime(timezone=True), nullable=False)
    period_end = db.Column(db.DateTime(timezone=True), nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    checkout = db.relationship("BillingCheckout")


class SavedRoutine(db.Model):
    __tablename__ = "saved_routines"

    id = db.Column(db.String(36), primary_key=True, default=new_public_id)
    user_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    steps = db.Column(db.JSON, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)


class DocumentRequest(db.Model):
    __tablename__ = "document_requests"

    id = db.Column(db.String(36), primary_key=True, default=new_public_id)
    user_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=False, index=True)
    token = db.Column(db.String(64), nullable=False, unique=True)
    title = db.Column(db.String(120), nullable=False)
    message = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    submitted_at = db.Column(db.DateTime(timezone=True), nullable=True)

    user = db.relationship("Usuario")
    items = db.relationship(
        "DocumentRequestItem",
        back_populates="request",
        cascade="all, delete-orphan",
        order_by="DocumentRequestItem.position",
    )


class DocumentRequestItem(db.Model):
    __tablename__ = "document_request_items"

    id = db.Column(db.String(36), primary_key=True, default=new_public_id)
    request_id = db.Column(db.String(36), db.ForeignKey("document_requests.id"), nullable=False, index=True)
    label = db.Column(db.String(120), nullable=False)
    position = db.Column(db.Integer, nullable=False)

    request = db.relationship("DocumentRequest", back_populates="items")
    files = db.relationship(
        "DocumentRequestFile",
        back_populates="item",
        cascade="all, delete-orphan",
        order_by="DocumentRequestFile.received_at",
    )


class DocumentRequestFile(db.Model):
    __tablename__ = "document_request_files"

    id = db.Column(db.String(36), primary_key=True, default=new_public_id)
    item_id = db.Column(db.String(36), db.ForeignKey("document_request_items.id"), nullable=False, index=True)
    original_filename = db.Column(db.String(255), nullable=False)
    storage_filename = db.Column(db.String(80), nullable=False)
    size_bytes = db.Column(db.BigInteger, nullable=False)
    received_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    item = db.relationship("DocumentRequestItem", back_populates="files")
