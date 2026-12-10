from typing import Sequence

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, ProjectMember, ProjectRole
from app.core.security import decode_access_token


oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/v1/auth/login"
)


# Supported permission groups
READ_ROLES = (
    ProjectRole.ADMIN.value,
    ProjectRole.PROJECT_MANAGER.value,
    ProjectRole.MEMBER.value,
    ProjectRole.VIEWER.value,
)

WRITE_ROLES = (
    ProjectRole.ADMIN.value,
    ProjectRole.PROJECT_MANAGER.value,
    ProjectRole.MEMBER.value,
)

MANAGEMENT_ROLES = (
    ProjectRole.ADMIN.value,
    ProjectRole.PROJECT_MANAGER.value,
)


# Authentication dependency
def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired access token",
        headers={"WWW-Authenticate": "Bearer"},
    )

    payload = decode_access_token(token)

    if payload is None:
        raise credentials_exception

    user_id = payload.get("sub")

    if not user_id:
        raise credentials_exception

    user = db.get(User, user_id)

    if user is None:
        raise credentials_exception

    return user


# Retrieve project-specific membership
def get_project_membership(
    db: Session,
    project_id: str,
    user_id: str,
) -> ProjectMember:

    membership = (
        db.query(ProjectMember)
        .filter(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
        .first()
    )

    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a member of this project",
        )

    return membership


# Reusable permission validation
def check_project_permission(
    db: Session,
    project_id: str,
    user_id: str,
    allowed_roles: Sequence[str],
) -> ProjectMember:

    membership = get_project_membership(
        db=db,
        project_id=project_id,
        user_id=user_id,
    )

    if membership.role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions for this action",
        )

    return membership


# RBAC dependency factory
def require_role(allowed_roles: Sequence[str]):

    roles = frozenset(allowed_roles)

    valid_roles = {
        role.value for role in ProjectRole
    }

    if not roles or not roles.issubset(valid_roles):
        raise ValueError("Invalid RBAC role configuration")

    def role_checker(
        project_id: str,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> ProjectMember:

        return check_project_permission(
            db=db,
            project_id=project_id,
            user_id=current_user.id,
            allowed_roles=roles,
        )

    return role_checker