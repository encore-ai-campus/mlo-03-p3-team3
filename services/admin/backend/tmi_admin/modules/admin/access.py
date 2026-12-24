from typing import Annotated

from fastapi import Depends

from tmi_admin.common.deps import require_role
from tmi_admin.core.errors import forbidden
from tmi_admin.db.base import utcnow
from tmi_admin.modules.accounts.models import User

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
