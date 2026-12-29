from typing import Annotated

from fastapi import APIRouter, Depends

from tmi_admin.common.deps import Db
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.admin.access import staff_only
from tmi_admin.modules.admin.policies import service
from tmi_admin.modules.admin.policies.schemas import Policy, RoleChange

router = APIRouter()
Admin = Annotated[User, Depends(staff_only("admin"))]


@router.get("/policies")
def policies(db: Db, user: Admin) -> dict:
    return service.policies(db)


@router.post("/policies", status_code=201)
def create_policy(payload: Policy, db: Db, user: Admin) -> dict:
    return service.save(db, user, payload)


@router.patch("/users/{handle}/role")
def assign_role(handle: str, payload: RoleChange, db: Db, user: Admin) -> dict:
    return service.assign(db, user, handle, payload)
