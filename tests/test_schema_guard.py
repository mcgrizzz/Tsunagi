import pytest

# No Anki schema migration has altered these tables (schema 11 through 18 only added indexes).
RAW_SQL_SURFACE = {
    "cards": {"id", "nid", "ord", "did", "type", "queue"},
    "notes": {"id", "mod", "mid"},
    "revlog": {"id", "cid", "usn", "ease", "ivl", "lastIvl", "factor", "time", "type"},
    "col": {"mod"},
}


@pytest.mark.parametrize("table", sorted(RAW_SQL_SURFACE))
def test_columns_we_rely_on_exist(col, table):
    have = {row[1] for row in col.db.all(f"pragma table_info({table})")}
    missing = RAW_SQL_SURFACE[table] - have
    assert not missing, (
        f"Anki's `{table}` table no longer has {sorted(missing)} - every raw "
        f"SQL statement naming them must be revisited (grep the adapters)"
    )
