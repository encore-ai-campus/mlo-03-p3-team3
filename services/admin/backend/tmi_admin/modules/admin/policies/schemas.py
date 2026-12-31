from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Role = Literal["member", "operator", "analyst"]


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=500)


class RoleChange(Change):
    expected: Role
    role: Role


class Policy(Change):
    rule_code: Literal["M02", "M03", "N01", "N02", "N04", "N09"]
    base_version: int = Field(ge=0)
    target: Literal["user", "post", "comment"]
    window_seconds: int = Field(ge=1, le=86400)
    threshold: int = Field(ge=1, le=100000)
    severity: Literal["low", "medium", "high", "critical"]
    active: bool
    terms: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list, max_length=50
    )

    @model_validator(mode="after")
    def validate_rule(self) -> Self:
        if self.rule_code.startswith("N") != (self.target == "user"):
            raise ValueError("규칙 대상을 확인하세요.")
        if self.rule_code == "N04" and (self.window_seconds % 10 or self.threshold < 2):
            raise ValueError("반복 검색은 10초 단위로 최소 2회부터 설정하세요.")
        if self.rule_code == "N09" and (self.window_seconds != 86400 or self.threshold > 100):
            raise ValueError("광고 클릭률은 하루(86400초) 기준이며 1~100%로 설정하세요.")
        if (self.rule_code == "M02") != bool(self.terms):
            raise ValueError("M02 규칙에만 탐지 표현이 필요합니다.")
        if len(self.terms) != len({x.casefold() for x in self.terms}):
            raise ValueError("중복된 표현이 있습니다.")
        return self
