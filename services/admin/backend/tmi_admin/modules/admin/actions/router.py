from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header

from tmi_admin.common.deps import Db
from tmi_admin.modules.admin.access import Operator
from tmi_admin.modules.admin.actions import service
from tmi_admin.modules.admin.actions.schemas import ActionRequest

router = APIRouter()


@router.post("/actions", status_code=201)
def act(
    payload: ActionRequest, user: Operator, db: Db, idempotency_key: Annotated[UUID, Header()]
) -> dict:
    return service.apply_action(db, user, payload, str(idempotency_key))
