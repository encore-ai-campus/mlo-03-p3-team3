from typing import Annotated

from fastapi import Depends

from app.common.deps import require_role
from app.core.errors import forbidden
from app.db.base import utcnow
from app.modules.accounts.models import User

OPERATIONS = ("admin", "operator")
ANALYTICS = ("admin", "analyst")


def staff_only(*roles: str):
    def check(user: Annotated[User, Depends(require_role(*roles))]) -> User:
        if user.is_suspended(utcnow()):
            raise forbidden()
        return user

    return check


Staff = Annotated[User, Depends(staff_only("admin", "operator", "analyst"))]
Operator = Annotated[User, Depends(staff_only(*OPERATIONS))]
Analyst = Annotated[User, Depends(staff_only(*ANALYTICS))]
