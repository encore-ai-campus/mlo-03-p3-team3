from fastapi import APIRouter

from app.common.deps import Db
from app.modules.admin.access import Staff
from app.modules.analytics.service import overview

router = APIRouter()


@router.get("/overview")
def get_overview(user: Staff, db: Db) -> dict:
    return overview(db, user.role)
