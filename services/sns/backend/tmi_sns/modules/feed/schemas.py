from pydantic import BaseModel


class InterestTag(BaseModel):
    name: str


class InterestTags(BaseModel):
    items: list[InterestTag]
