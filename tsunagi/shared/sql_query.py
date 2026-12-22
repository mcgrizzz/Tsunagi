"""`~=` stays in Python: SQLite's lower() folds only ASCII, the DSL folds Unicode."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .filtering import Clause, parse_where

SEARCH_CHUNK = 5000


@dataclass(frozen=True)
class Column:
    sql: str
    kind: str


Restriction = Callable[[List[Any]], Optional[Tuple[str, List[Any]]]]


@dataclass(frozen=True)
class ColumnSource:
    table: str
    columns: Mapping[str, Column]
    run: Callable[[str, Sequence[Any]], List[int]]
    restrictions: Mapping[str, Restriction] = field(default_factory=dict)
    rows: Optional[Callable[[str, Sequence[Any]], List[Sequence[Any]]]] = None
    search_condition: Optional[Callable[[str], Tuple[str, Sequence[Any]]]] = None


def _is_int(v: Any) -> bool:
    return type(v) is int


_MATCHES = {"int": _is_int, "bool": lambda v: type(v) is bool, "text": lambda v: type(v) is str}
_SQL_OPS = {"==": "=", "!=": "!=", "<": "<", "<=": "<=", ">": ">", ">=": ">="}


def _pushed(column: Column, clause: Clause) -> Optional[Tuple[str, List[Any]]]:
    ok = _MATCHES[column.kind]
    if clause.op in ("in", "not in"):
        values = clause.value
        if not isinstance(values, list) or not values or not all(ok(v) for v in values):
            return None
        marks = ",".join("?" for _ in values)
        return f"({column.sql}) {clause.op} ({marks})", [
            int(v) if column.kind == "bool" else v for v in values
        ]
    if clause.op not in _SQL_OPS or not ok(clause.value):
        return None
    if clause.op not in ("==", "!=") and column.kind != "int":
        return None
    value = int(clause.value) if column.kind == "bool" else clause.value
    return f"({column.sql}) {_SQL_OPS[clause.op]} ?", [value]


def _restricted(restriction: Restriction, clause: Clause) -> Optional[Tuple[str, List[Any]]]:
    if clause.op == "==":
        return restriction([clause.value])
    if clause.op == "in" and isinstance(clause.value, list) and clause.value:
        return restriction(list(clause.value))
    return None


@dataclass(frozen=True)
class Compiled:
    condition: str
    args: Tuple[Any, ...]
    pushed: int
    exact: int = 0


def compile_where(source: ColumnSource, where: Optional[List[str]]) -> Compiled:
    parts: List[str] = []
    args: List[Any] = []
    exact = 0
    for text in where or []:
        clause = parse_where(text)
        if len(clause.tokens) != 1:
            continue
        name = clause.tokens[0]
        if name in source.columns:
            done = _pushed(source.columns[name], clause)
            exact += done is not None
        elif name in source.restrictions:
            done = _restricted(source.restrictions[name], clause)
        else:
            done = None
        if done is not None:
            parts.append(f"({done[0]})")
            args.extend(done[1])
    return Compiled(" and ".join(parts), tuple(args), len(parts), exact)


def _where(*conditions: str) -> str:
    kept = [c for c in conditions if c]
    return " where " + " and ".join(kept) if kept else ""


def page_ids(
    source: ColumnSource, compiled: Compiled, after: Optional[int], limit: int
) -> List[int]:
    keyset = "id > ?" if after is not None else ""
    sql = f"select id from {source.table}{_where(keyset, compiled.condition)} order by id limit ?"
    return source.run(
        sql, ([int(after)] if after is not None else []) + list(compiled.args) + [int(limit)]
    )


def ordered_page(
    source: ColumnSource,
    name: str,
    descending: bool,
    compiled: Compiled,
    after: Optional[Tuple[Any, int]],
    limit: int,
    condition: str = "",
    condition_args: Sequence[Any] = (),
) -> List[Sequence[Any]]:
    assert source.rows is not None
    expr = source.columns[name].sql
    keyset, keyset_args = "", []
    if after is not None:
        keyset = f"(({expr}) {'<' if descending else '>'} ? or (({expr}) = ? and id > ?))"
        keyset_args = [after[0], after[0], int(after[1])]
    sql = (
        f"select ({expr}), id from {source.table}{_where(condition, compiled.condition, keyset)} "
        f"order by ({expr}) {'desc' if descending else 'asc'}, id limit ?"
    )
    return source.rows(sql, list(condition_args) + list(compiled.args) + keyset_args + [int(limit)])


def count(
    source: ColumnSource,
    compiled: Compiled,
    condition: str = "",
    condition_args: Sequence[Any] = (),
) -> int:
    return int(
        source.run(
            f"select count(*) from {source.table}{_where(condition, compiled.condition)}",
            list(condition_args) + list(compiled.args),
        )[0]
    )


def all_ids(source: ColumnSource, compiled: Compiled) -> List[int]:
    return source.run(
        f"select id from {source.table}{_where(compiled.condition)} order by id",
        list(compiled.args),
    )


def filter_ids(source: ColumnSource, compiled: Compiled, ids: Sequence[int]) -> List[int]:
    out: List[int] = []
    ordered = sorted({int(i) for i in ids})
    for start in range(0, len(ordered), SEARCH_CHUNK):
        chunk = ",".join(str(i) for i in ordered[start : start + SEARCH_CHUNK])
        out.extend(
            source.run(
                f"select id from {source.table}{_where(f'id in ({chunk})', compiled.condition)} order by id",
                list(compiled.args),
            )
        )
    return out


def first_per_value(source: ColumnSource, name: str, ids: Sequence[int]) -> List[int]:
    assert source.rows is not None
    expr = source.columns[name].sql
    values: Dict[int, Any] = {}
    ordered = sorted({int(i) for i in ids})
    for start in range(0, len(ordered), SEARCH_CHUNK):
        chunk = ",".join(str(i) for i in ordered[start : start + SEARCH_CHUNK])
        values.update(
            (int(row[0]), row[1])
            for row in source.rows(
                f"select id, ({expr}) from {source.table} where id in ({chunk})", []
            )
        )
    seen: set = set()
    out: List[int] = []
    for i in ids:
        if i in values and values[i] not in seen:
            seen.add(values[i])
            out.append(i)
    return out


def first_by_id(
    source: ColumnSource,
    name: str,
    compiled: Compiled,
    descending: bool,
    ids: Optional[Sequence[int]] = None,
    condition: str = "",
    condition_args: Sequence[Any] = (),
) -> List[int]:
    agg = "max" if descending else "min"
    expr = source.columns[name].sql
    args = list(condition_args) + list(compiled.args)
    if ids is None:
        found = source.run(
            f"select {agg}(id) from {source.table}{_where(condition, compiled.condition)} "
            f"group by ({expr})",
            args,
        )
    else:
        assert source.rows is not None
        best: Dict[Any, int] = {}
        ordered = sorted({int(i) for i in ids})
        for start in range(0, len(ordered), SEARCH_CHUNK):
            chunk = ",".join(str(i) for i in ordered[start : start + SEARCH_CHUNK])
            for value, rid in source.rows(
                f"select ({expr}), {agg}(id) from {source.table}"
                f"{_where(f'id in ({chunk})', condition, compiled.condition)} group by ({expr})",
                args,
            ):
                if value not in best or (rid > best[value] if descending else rid < best[value]):
                    best[value] = int(rid)
        found = list(best.values())
    return sorted((int(i) for i in found), reverse=descending)
