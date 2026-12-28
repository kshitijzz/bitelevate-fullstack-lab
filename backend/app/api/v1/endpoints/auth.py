from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    HTTPException,
    Response,
    status,
)

import logging

from kombu.exceptions import OperationalError
from redis.exceptions import RedisError

from app.core.worker import send_welcome_notification


from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.models.refresh_token import RefreshToken

from app.schemas import (
    UserRegister,
    UserResponse,
    UserLogin,
    TokenResponse,
)

from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    hash_refresh_token,
    REFRESH_TOKEN_EXPIRE_DAYS,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Authentication"],
)


# Dummy hash reduces timing differences between
# unknown users and incorrect passwords.
DUMMY_PASSWORD_HASH = hash_password(
    "DummyPassword@123"
)


def utc_now():
    return datetime.now(
        timezone.utc
    ).replace(tzinfo=None)


def invalid_credentials():
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid email or password",
        headers={"WWW-Authenticate": "Bearer"},
    )


def invalid_refresh_token():
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired refresh token",
    )


# Create and store a new refresh token
def issue_refresh_token(
    db: Session,
    user_id: str,
) -> str:
    raw_token = create_refresh_token()

    token_record = RefreshToken(
        user_id=user_id,
        token_hash=hash_refresh_token(raw_token),
        expires_at=utc_now() + timedelta(
            days=REFRESH_TOKEN_EXPIRE_DAYS
        ),
    )

    db.add(token_record)

    return raw_token


# Set secure refresh token cookie
def set_refresh_cookie(
    response: Response,
    refresh_token: str,
):
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=True,
        samesite="lax",
        max_age=REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        path="/api/v1/auth/refresh",
    )

    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


# User registration
@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_user(
    user_in: UserRegister,
    db: Session = Depends(get_db),
):
    email = user_in.email

    existing_user = (
        db.query(User)
        .filter(func.lower(User.email) == email)
        .first()
    )

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email is already registered",
        )

    hashed_password = hash_password(
        user_in.password.get_secret_value()
    )

    user = User(
        name=user_in.name,
        email=email,
        hashed_password=hashed_password,
    )

    try:
        db.add(user)
        db.commit()

    except IntegrityError:
        db.rollback()

        existing_user = (
            db.query(User)
            .filter(func.lower(User.email) == email)
            .first()
        )

        if existing_user:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email is already registered",
            )

        raise

    db.refresh(user)

    # Queue the welcome notification only after
    # the user has been successfully committed.
    try:
        send_welcome_notification.delay(user.id)

    except (OperationalError, RedisError):
        logger.exception(
            "Failed to enqueue welcome notification for user_id=%s",
            user.id,
        )

    return user


# User login
@router.post(
    "/login",
    response_model=TokenResponse,
)
def login_user(
    user_in: UserLogin,
    response: Response,
    db: Session = Depends(get_db),
):
    user = (
        db.query(User)
        .filter(
            func.lower(User.email) == user_in.email
        )
        .first()
    )

    stored_hash = (
        user.hashed_password
        if user and user.hashed_password
        else DUMMY_PASSWORD_HASH
    )

    password_valid = verify_password(
        user_in.password.get_secret_value(),
        stored_hash,
    )

    if (
        not user
        or not user.hashed_password
        or not password_valid
    ):
        raise invalid_credentials()

    access_token = create_access_token(
        user_id=user.id
    )

    refresh_token = issue_refresh_token(
        db=db,
        user_id=user.id,
    )

    db.commit()

    set_refresh_cookie(
        response,
        refresh_token,
    )

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
    )


# Refresh access token and rotate refresh token
@router.post(
    "/refresh",
    response_model=TokenResponse,
)
def refresh_access_token(
    response: Response,
    refresh_token: Optional[str] = Cookie(
        default=None
    ),
    db: Session = Depends(get_db),
):
    if not refresh_token:
        raise invalid_refresh_token()

    token_hash = hash_refresh_token(
        refresh_token
    )

    now = utc_now()

    token_record = (
        db.query(RefreshToken)
        .filter(
            RefreshToken.token_hash == token_hash,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > now,
        )
        .first()
    )

    if token_record is None:
        raise invalid_refresh_token()

    user = db.get(
        User,
        token_record.user_id,
    )

    if user is None:
        raise invalid_refresh_token()

    # Atomically revoke the old refresh token.
    # Prevent two concurrent requests from
    # successfully using the same token.
    updated_rows = (
        db.query(RefreshToken)
        .filter(
            RefreshToken.id == token_record.id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > utc_now(),
        )
        .update(
            {"revoked_at": utc_now()},
            synchronize_session=False,
        )
    )

    if updated_rows != 1:
        db.rollback()
        raise invalid_refresh_token()

    # Generate a new access token.
    access_token = create_access_token(
        user_id=user.id
    )

    # Generate a replacement refresh token.
    new_refresh_token = issue_refresh_token(
        db=db,
        user_id=user.id,
    )

    # Revocation and replacement happen
    # within the same database transaction.
    db.commit()

    set_refresh_cookie(
        response,
        new_refresh_token,
    )

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
    )