from typing import Dict, Generic, List, Literal, Optional, Sequence, TypedDict, TypeVar, Union

from pydantic import BaseModel, Field
from pydantic.generics import GenericModel

Scalar = Union[str, int, float, bool, None]


class RequestBody(BaseModel):
    class Config:
        extra = "forbid"


class AliasedRequestBody(RequestBody):
    class Config(RequestBody.Config):
        allow_population_by_field_name = True


def coded(values: Dict[int, str]) -> dict:
    return {"x-values": {str(code): name for code, name in values.items()}}


_Nullable = TypedDict("_Nullable", {"x-nullable": bool})
NULLABLE: _Nullable = {"x-nullable": True}


def derived(*resources: str) -> dict:
    return {"x-from": list(resources)}


class ErrorBody(BaseModel):
    detail: str = Field(
        description="What went wrong, for the app to show; it can quote note content. Never parse it"
    )
    reason: Optional[Literal["busy", "closed", "syncing"]] = Field(
        None,
        description=(
            "On a 503, why Anki can't answer now: busy (it didn't answer in time), closed (no collection "
            "is open, e.g. during a full sync) or syncing; null otherwise"
        ),
        **NULLABLE,
    )


class ProjectedObject(BaseModel):
    class Config:
        extra = "allow"


class VerbResult(BaseModel):
    affected: int
    stats: dict


# Generic paginated envelope; covariant + Sequence fixes list invariance issues.
# Must be GenericModel (not BaseModel + Generic): parametrizing a plain
# BaseModel leaks typing's __orig_class__ into __dict__/.dict() output.
T = TypeVar("T", covariant=True)


class Paginated(GenericModel, Generic[T]):
    items: Sequence[T]
    next_cursor: Optional[str] = None
    stats: dict
    total: Optional[int] = Field(
        None, description="With include=total: every row the query matches, across all pages"
    )


class MutationResult(GenericModel, Generic[T]):
    result: T
    stats: dict


class DeletionResult(BaseModel):
    success: bool
    affected_ids: List[int]
    stats: dict


class QueryRequest(RequestBody):
    select: Optional[str] = None
    where: Optional[List[str]] = None
    search: Optional[str] = None
    shape: Literal["object", "scalar"] = "object"
    order: Optional[str] = None
    distinct_on: Optional[str] = None
    include: Optional[str] = None
    limit: Optional[int] = Field(
        default=None,
        ge=0,
        description="Maximum results in this response; 0 for none (with include=total, the count alone). Omit to return all matches; no fixed upper cap.",
    )
    cursor: Optional[str] = None
