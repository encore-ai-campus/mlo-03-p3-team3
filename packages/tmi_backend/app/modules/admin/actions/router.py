from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header

from app.common.deps import Db
from app.modules.admin.access import Operator
from app.modules.admin.actions import service
from app.modules.admin.actions.schemas import ActionRequest

router = APIRouter()


@router.post("/actions", status_code=201)
def act(
    payload: ActionRequest, user: Operator, db: Db, idempotency_key: Annotated[UUID, Header()]
) -> dict:
    return service.apply_action(db, user, payload, str(idempotency_key))
