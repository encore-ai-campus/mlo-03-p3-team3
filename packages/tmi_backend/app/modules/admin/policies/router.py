from typing import Annotated

from fastapi import APIRouter, Depends

from app.common.deps import Db
from app.modules.accounts.models import User
from app.modules.admin.access import staff_only
from app.modules.admin.policies import service
from app.modules.admin.policies.schemas import Policy, RoleChange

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
