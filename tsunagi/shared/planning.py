from __future__ import annotations

from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
    TypeGuard,
    Union,
)

from .filtering import parse_where
from .schemas.wrappers import Scalar
from .selecting import selected_top_fields
from .sql_query import ColumnSource, all_ids, compile_where, filter_ids
from .sql_query import page_ids as sql_page_ids

Row = Union[Mapping[str, Any], Any]

Wants = Optional[Set[str]]

FetchAllFn = Callable[[Wants], List[Row]]
FetchValuesFn = Callable[[Sequence[Any], Wants], List[Row]]
FetchColumnsFn = Callable[[Wants], List[Row]]
CoerceFn = Callable[[Any], Optional[Any]]
SearchIdsFn = Callable[[str], List[int]]
BoundIdsFn = Callable[[], List[int]]

CreateFn = Callable[[Dict[str, Any]], Row]
PatchFn = Callable[[int, Dict[str, Any]], Row]
DeleteFn = Callable[[int], bool]

SubresourceCreateFn = Callable[[int, Dict[str, Any]], Row]
SubresourcePatchFn = Callable[[int, Any, Dict[str, Any]], Row]
SubresourceDeleteFn = Callable[[int, Any], Row]
SubresourceReorderFn = Callable[[int, List[Any]], Row]


@dataclass(frozen=True)
class IndexSpec:
    path: Tuple[str, ...]
    fetch_values: FetchValuesFn
    coerce: Optional[CoerceFn] = None


PageIdsFn = Callable[[Optional[int], int], List[int]]


@dataclass(frozen=True)
class SearchSpec:
    find_ids: SearchIdsFn
    hydrate: FetchValuesFn
    # A real search query can't use it - Anki search ids only come as a full list.
    page_ids: Optional[PageIdsFn] = None
    id_field: Optional[str] = None
    rows: Optional[Callable[[str, Optional[Set[str]]], List[Any]]] = None
    reads: Tuple[str, ...] = ()


@dataclass(frozen=True)
class ScanSpec:
    find_ids: BoundIdsFn
    hydrate: FetchValuesFn


@dataclass(frozen=True)
class OrderSpec:
    names: Callable[[], List[str]]
    documented: Sequence[str]
    ordered_ids: Callable[[str, str, bool], List[int]]
    by_column: bool = False


@dataclass
class SubresourceMutations:
    json_key: str
    path_name: Optional[str] = None
    id_field: str = "name"
    id_type: str = "str"
    create: Optional[SubresourceCreateFn] = None
    create_body: Optional[type] = None
    patch: Optional[SubresourcePatchFn] = None
    patch_body: Optional[type] = None
    delete: Optional[SubresourceDeleteFn] = None
    reorder: Optional[SubresourceReorderFn] = None


@dataclass
class MutationCaps:
    create: Optional[CreateFn] = None
    create_body: Optional[type] = None
    patch: Optional[PatchFn] = None
    patch_body: Optional[type] = None
    delete: Optional[DeleteFn] = None
    subresources: Dict[str, SubresourceMutations] = field(default_factory=dict)


@dataclass
class SourceCaps:
    fetch_all: Optional[FetchAllFn] = None
    indices: Optional[List[IndexSpec]] = None
    columns_fetchers: Optional[Dict[FrozenSet[str], FetchColumnsFn]] = None
    search: Optional[SearchSpec] = None
    mutations: Optional[MutationCaps] = None
    scan: Optional[ScanSpec] = None
    expensive_groups: tuple[FrozenSet[str], ...] = ()
    sql: Optional[ColumnSource] = None
    order: Optional[OrderSpec] = None
    key_type: type = int
    searched: Optional[Callable[[str, Wants], List[Row]]] = None


@dataclass(frozen=True)
class FetchPlan:
    mode: str
    fetch: FetchAllFn


@dataclass(frozen=True)
class IdPlan:
    mode: str
    find_ids: Callable[[], Sequence[str | int | float]]
    hydrate: FetchValuesFn
    page_ids: Optional[PageIdsFn] = None
    rows: Optional[FetchAllFn] = None


Plan = FetchPlan | IdPlan


def _dedupe_indices(xs):
    seen = {}
    out = []
    for x in xs:  # dicts are insertion-ordered (Py3.7+)
        if x not in seen:
            seen[x] = None
            out.append(x)
    return out


def _index_values(idx: IndexSpec, clause: Any) -> List[Scalar]:
    if tuple(clause.tokens) != idx.path:
        return []
    if clause.op == "==":
        vals = [clause.value]
    elif clause.op == "in" and isinstance(clause.value, list):
        vals = list(clause.value)
    else:
        return []

    scalars: List[Scalar] = [v for v in vals if isinstance(v, (str, int, float, bool)) or v is None]
    if idx.coerce is not None:
        coerced: List[Scalar] = []
        for v in scalars:
            nv = idx.coerce(v)
            if nv is not None:
                coerced.append(nv)
        scalars = coerced
    return _dedupe_indices(scalars)


def _non_null_ids(values: Sequence[Scalar]) -> TypeGuard[Sequence[str | int | float]]:
    return None not in values


def _index_plan(caps: SourceCaps, where_params: Optional[List[str]]) -> Optional[Plan]:
    if not (caps.indices and where_params):
        return None
    for idx in caps.indices:
        for w in where_params:
            scalars = _index_values(idx, parse_where(w))
            if not scalars:
                continue
            if idx.path == ("id",):
                if not _non_null_ids(scalars):
                    raise TypeError("An index returned a null row ID")
                return IdPlan("index", find_ids=lambda vals=scalars: vals, hydrate=idx.fetch_values)
            return FetchPlan(
                "index",
                fetch=lambda wants=None, idx=idx, vals=scalars: idx.fetch_values(vals, wants),
            )
    return None


def _columns_plan(
    caps: SourceCaps, select_text: Optional[str], where_params: Optional[List[str]]
) -> Optional[Plan]:
    if not caps.columns_fetchers:
        return None
    tops = selected_top_fields(select_text)
    if not tops:
        return None
    needed = set(tops)
    for w in where_params or []:
        needed.add(parse_where(w).tokens[0])
    for fs, fetcher in caps.columns_fetchers.items():
        if needed.issubset(fs):
            return FetchPlan("columns", fetcher)
    return None


def _search_hydrator(spec: SearchSpec) -> FetchValuesFn:
    def hydrate(ids, wants=None):
        if spec.id_field is not None and wants == {spec.id_field}:
            return [{spec.id_field: int(value)} for value in ids]
        return spec.hydrate(ids, wants)

    return hydrate


def _search_rows(
    spec: SearchSpec, query: str
) -> Optional[Callable[[Optional[Set[str]]], List[Any]]]:
    rows = spec.rows
    if rows is None:
        return None
    return lambda wants: rows(query, wants)


def _sql_plan(
    caps: SourceCaps, where_params: Optional[List[str]], search: Optional[str]
) -> Optional[Plan]:
    if caps.sql is None or caps.search is None or not where_params:
        return None
    compiled = compile_where(caps.sql, where_params)
    if not compiled.pushed:
        return None
    source, spec = caps.sql, caps.search
    hydrate = _search_hydrator(spec)
    if search is not None and search.strip():
        return IdPlan(
            "sql",
            find_ids=lambda: filter_ids(source, compiled, spec.find_ids(search)),
            hydrate=hydrate,
        )
    return IdPlan(
        "sql",
        find_ids=lambda: all_ids(source, compiled),
        hydrate=hydrate,
        page_ids=lambda after, limit: sql_page_ids(source, compiled, after, limit),
    )


def make_plan(
    select_text: Optional[str],
    where_params: Optional[List[str]],
    caps: SourceCaps,
    search: Optional[str] = None,
) -> Plan:
    plan = _sql_plan(caps, where_params, search)
    if plan is not None:
        return plan
    searched = caps.searched
    if search is not None:
        if searched is not None:
            return FetchPlan("full", lambda wants: searched(search, wants))
        if caps.search is None:
            raise ValueError("search is not supported for this resource")
        spec, q = caps.search, search
        return IdPlan(
            "search",
            find_ids=lambda: spec.find_ids(q),
            hydrate=_search_hydrator(spec),
            rows=_search_rows(spec, q),
        )

    plan = _index_plan(caps, where_params)
    if plan is not None:
        return plan

    plan = _columns_plan(caps, select_text, where_params)
    if plan is not None:
        return plan

    if caps.scan is not None:
        return IdPlan("scan", find_ids=caps.scan.find_ids, hydrate=caps.scan.hydrate)

    if caps.fetch_all is not None:
        return FetchPlan("full", caps.fetch_all)
    if searched is not None:
        return FetchPlan("full", lambda wants: searched("", wants))

    if caps.search is not None:
        spec = caps.search
        return IdPlan(
            "scan",
            find_ids=lambda: spec.find_ids(""),
            hydrate=_search_hydrator(spec),
            page_ids=spec.page_ids,
            rows=_search_rows(spec, ""),
        )

    raise ValueError("resource has no way to enumerate rows")
