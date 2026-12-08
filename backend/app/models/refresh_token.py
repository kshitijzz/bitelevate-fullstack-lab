from datetime import datetime, timezone

from sqlalchemy import Column, String, DateTime, ForeignKey

from app.models.base import Base, generate_uuid


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id = Column(
        String,
        primary_key=True,
        default=generate_uuid,
    )

    user_id = Column(
        String,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    token_hash = Column(
        String(64),
        unique=True,
        nullable=False,
        index=True,
    )

    expires_at = Column(
        DateTime,
        nullable=False,
    )

    revoked_at = Column(
        DateTime,
        nullable=True,
    )

    created_at = Column(
        DateTime,
        default=lambda: datetime.now(
            timezone.utc
        ).replace(tzinfo=None),
        nullable=False,
    )