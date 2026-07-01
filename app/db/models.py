from datetime import datetime
from enum import StrEnum

from sqlalchemy import JSON, DateTime, Enum, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


# ============================================================
# Enums
# ============================================================
class LeadStatus(StrEnum):
    NEW = "new"
    CONTACTED = "contacted"
    REPLIED = "replied"
    ENGAGED = "engaged"
    AWARENESS = "awareness"
    UNSUBSCRIBED = "unsubscribed"


class DraftStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    EDITED = "edited"
    DISCARDED = "discarded"
    SENT = "sent"


class ReplyIntent(StrEnum):
    INTERESTED = "interested"
    OBJECTION = "objection"
    QUESTION = "question"
    REFERRAL = "referral"
    UNSUBSCRIBE = "unsubscribe"
    NOT_NOW = "not_now"
    OUT_OF_OFFICE = "out_of_office"
    OTHER = "other"


class BrandRole(StrEnum):
    OWNER = "owner"      # full control of brand settings + approvals
    REVIEWER = "reviewer"  # can approve / edit / discard drafts
    VIEWER = "viewer"    # read-only stats


# ============================================================
# Tenancy + auth
# ============================================================
class Brand(Base):
    """A brand the agent runs campaigns for. Agency = many brands."""

    __tablename__ = "brands"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)

    # Sender identity (used in every draft)
    sender_name: Mapped[str] = mapped_column(String(128))
    sender_email: Mapped[str] = mapped_column(String(320))
    sender_signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    calendar_link: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # What the brand sells (fed into Claude prompts)
    product_name: Mapped[str] = mapped_column(String(128))
    product_description: Mapped[str] = mapped_column(Text)
    value_props: Mapped[dict] = mapped_column(JSON, default=dict)
    # value_props example:
    # {"pain": "...", "solution": "...", "proof": "...",
    #  "competitors": ["Clari","Gong"], "differentiator": "..."}

    # Voice / tone overrides
    voice_settings: Mapped[dict] = mapped_column(JSON, default=dict)
    # voice_settings example:
    # {"formality": "casual", "extra_rules": ["never use the word 'enterprise'"]}

    # Routing
    slack_channel: Mapped[str | None] = mapped_column(String(128), nullable=True)
    smartlead_account_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    campaigns: Mapped[list["Campaign"]] = relationship(back_populates="brand")
    members: Mapped[list["BrandUser"]] = relationship(back_populates="brand")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    brand_memberships: Mapped[list["BrandUser"]] = relationship(back_populates="user")


class BrandUser(Base):
    """User × Brand × Role join table."""

    __tablename__ = "brand_users"
    __table_args__ = (UniqueConstraint("user_id", "brand_id", name="uq_user_brand"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    brand_id: Mapped[int] = mapped_column(ForeignKey("brands.id"))
    role: Mapped[BrandRole] = mapped_column(Enum(BrandRole), default=BrandRole.REVIEWER)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped[User] = relationship(back_populates="brand_memberships")
    brand: Mapped[Brand] = relationship(back_populates="members")


class MagicLinkToken(Base):
    """One-time login token sent to user's email."""

    __tablename__ = "magic_link_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# ============================================================
# Campaign + Lead + Reply + Draft (now scoped by brand)
# ============================================================
class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brands.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    smartlead_campaign_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    apollo_search_params: Mapped[dict] = mapped_column(JSON, default=dict)
    variants: Mapped[list] = mapped_column(JSON, default=list)  # A/B variants
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    brand: Mapped[Brand] = relationship(back_populates="campaigns")
    leads: Mapped[list["Lead"]] = relationship(back_populates="campaign")


class Lead(Base):
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    apollo_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    enrichment: Mapped[dict] = mapped_column(JSON, default=dict)  # Clay-enriched fields
    engagement_score: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[LeadStatus] = mapped_column(Enum(LeadStatus), default=LeadStatus.NEW)
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("campaigns.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    campaign: Mapped[Campaign | None] = relationship(back_populates="leads")
    replies: Mapped[list["Reply"]] = relationship(back_populates="lead")


class Reply(Base):
    __tablename__ = "replies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"))
    smartlead_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    thread: Mapped[list] = mapped_column(JSON, default=list)
    body: Mapped[str] = mapped_column(Text)
    intent: Mapped[ReplyIntent | None] = mapped_column(Enum(ReplyIntent), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    lead: Mapped[Lead] = relationship(back_populates="replies")
    drafts: Mapped[list["Draft"]] = relationship(back_populates="reply")


class Draft(Base):
    __tablename__ = "drafts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    reply_id: Mapped[int] = mapped_column(ForeignKey("replies.id"))
    draft_text: Mapped[str] = mapped_column(Text)
    final_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[DraftStatus] = mapped_column(Enum(DraftStatus), default=DraftStatus.PENDING)
    slack_message_ts: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approver: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    reply: Mapped[Reply] = relationship(back_populates="drafts")
