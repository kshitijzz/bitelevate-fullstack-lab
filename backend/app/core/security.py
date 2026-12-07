from typing import Optional

from passlib.context import CryptContext


pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto",
    bcrypt__rounds=12,
    bcrypt__truncate_error=True,
)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, hashed: Optional[str]) -> bool:
    if not hashed:
        return False

    if len(password.encode("utf-8")) > 72:
        return False

    try:
        return pwd_context.verify(password, hashed)
    except ValueError:
        return False