"""
Route-factory tests over an in-memory fake resource - no Anki involved.

Exercises the whole HTTP pipeline: planner, where-DSL, select projection,
keyset pagination, mutations, and subresource CRUD.
"""

import copy

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tsunagi.shared.errors import (
    AnkiBusyError,
    CollectionUnavailableError,
    ResourceNotFoundError,
    register_exception_handlers,
)
from tsunagi.shared.errors import ValidationError as TsunagiValidationError
from tsunagi.shared.planning import (
    IndexSpec,
    MutationCaps,
    SearchSpec,
    SourceCaps,
    SubresourceMutations,
)
from tsunagi.shared.route_factory import (
    HYDRATE_CHUNK,
    create_resource_routes,
    make_id_getter,
)
from tsunagi.shared.schemas.wrappers import ProjectedObject

SEED = [
    {
        "id": 1,
        "name": "Basic",
        "type": 0,
        "fields": [{"name": "Front", "ord": 0}, {"name": "Back", "ord": 1}],
    },
    {"id": 2, "name": "Cloze", "type": 1, "fields": [{"name": "Text", "ord": 0}]},
    {"id": 3, "name": "Basic (typed)", "type": 0, "fields": [{"name": "Front", "ord": 0}]},
]


class FakeStore:
    def __init__(self):
        self.rows = copy.deepcopy(SEED)

    def _get(self, rid):
        for r in self.rows:
            if r["id"] == rid:
                return r
        return None

    # --- queries ---
    def fetch_all(self, wants=None):
        return copy.deepcopy(self.rows)

    def fetch_by_ids(self, ids, wants=None):
        return [copy.deepcopy(r) for r in self.rows if r["id"] in set(ids)]

    def fetch_id_name(self, wants=None):
        return [{"id": r["id"], "name": r["name"]} for r in self.rows]

    # --- mutations ---
    def create(self, data):
        new = {
            "id": max((r["id"] for r in self.rows), default=0) + 1,
            "name": data["name"],
            "type": data.get("type", 0),
            "fields": [],
        }
        self.rows.append(new)
        return copy.deepcopy(new)

    def patch(self, rid, updates):
        row = self._get(rid)
        if row is None:
            raise ResourceNotFoundError("model", rid)
        row.update({k: v for k, v in updates.items() if k in ("name", "type")})
        return copy.deepcopy(row)

    def delete(self, rid):
        row = self._get(rid)
        if row is None:
            return False
        self.rows.remove(row)
        return True

    # --- subresource (fields) ---
    def _parent(self, rid):
        row = self._get(rid)
        if row is None:
            raise ResourceNotFoundError("model", rid)
        return row

    def field_create(self, rid, data):
        row = self._parent(rid)
        row["fields"].append({"name": data["name"], "ord": len(row["fields"])})
        return copy.deepcopy(row)

    def field_patch(self, rid, name, updates):
        row = self._parent(rid)
        for f in row["fields"]:
            if f["name"] == name:
                f.update(updates)
                return copy.deepcopy(row)
        raise TsunagiValidationError(f"field '{name}' not found")

    def field_delete(self, rid, name):
        row = self._parent(rid)
        row["fields"] = [f for f in row["fields"] if f["name"] != name]
        return copy.deepcopy(row)

    def field_reorder(self, rid, order):
        row = self._parent(rid)
        by_name = {f["name"]: f for f in row["fields"]}
        if set(order) != set(by_name):
            raise TsunagiValidationError("order mismatch")
        row["fields"] = [by_name[n] for n in order]
        return copy.deepcopy(row)


def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


@pytest.fixture()
def store():
    return FakeStore()


@pytest.fixture()
def client(store):
    caps = SourceCaps(
        fetch_all=store.fetch_all,
        indices=[IndexSpec(path=("id",), fetch_values=store.fetch_by_ids, coerce=_int_or_none)],
        columns_fetchers={frozenset({"id", "name"}): store.fetch_id_name},
        mutations=MutationCaps(
            create=store.create,
            patch=store.patch,
            delete=store.delete,
            subresources={
                "fields": SubresourceMutations(
                    json_key="fields",
                    id_field="name",
                    create=store.field_create,
                    patch=store.field_patch,
                    delete=store.field_delete,
                    reorder=store.field_reorder,
                ),
            },
        ),
    )
    app = FastAPI()
    app.include_router(
        create_resource_routes(
            path="/v1/things",
            caps=caps,
            row_model=ProjectedObject,
            id_getter=make_id_getter("id"),
            resource_name="thing",
            resource_plural="things",
            permission_resource="notes",
            tag="Things",
        )
    )
    return TestClient(app)


class TestQueries:
    def test_list_all(self, client):
        body = client.get("/v1/things").json()
        assert [r["id"] for r in body["items"]] == [1, 2, 3]
        assert body["next_cursor"] is None
        assert "duration_ms" in body["stats"]

    def test_where_filter(self, client):
        body = client.get("/v1/things", params={"where": "type==0"}).json()
        assert [r["id"] for r in body["items"]] == [1, 3]

    def test_where_on_index_still_post_filters(self, client):
        body = client.get(
            "/v1/things", params=[("where", "id in [1,2]"), ("where", "type==1")]
        ).json()
        assert [r["id"] for r in body["items"]] == [2]

    def test_index_prefilter_is_a_superset(self, client):
        # coerce drops "abc" from the index prefilter, which only ever
        # NARROWS the prefetch - the dropped value could match no row, and
        # the full where predicate still runs on what came back.
        body = client.get("/v1/things", params={"where": 'id in [1, "abc"]'}).json()
        assert [r["id"] for r in body["items"]] == [1]

    def test_index_clause_with_no_usable_values_falls_through(self, client):
        # Every value uncoercible -> the index tier declines; the fallback
        # tier's post-filter reports the honest empty result, not an error.
        resp = client.get("/v1/things", params={"where": 'id in ["abc"]'})
        assert resp.status_code == 200
        assert resp.json()["items"] == []

    def test_select_projection(self, client):
        body = client.get("/v1/things", params={"select": "id,name", "shape": "object"}).json()
        assert body["items"][0] == {"id": 1, "name": "Basic"}

    def test_select_single_field_returns_objects_unless_scalar(self, client):
        body = client.get("/v1/things", params={"select": "name"}).json()
        assert body["items"] == [{"name": "Basic"}, {"name": "Cloze"}, {"name": "Basic (typed)"}]
        body = client.get("/v1/things", params={"select": "name", "shape": "scalar"}).json()
        assert body["items"] == ["Basic", "Cloze", "Basic (typed)"]
        assert (
            client.get("/v1/things", params={"select": "name", "shape": "auto"}).status_code == 422
        )

    def test_nested_select(self, client):
        body = client.get(
            "/v1/things", params={"select": "fields[].name", "where": "id==1", "shape": "object"}
        ).json()
        assert body["items"] == [{"fields": ["Front", "Back"]}]

    def test_pagination_flow(self, client):
        p1 = client.get("/v1/things", params={"limit": 2}).json()
        assert [r["id"] for r in p1["items"]] == [1, 2]
        p2 = client.get("/v1/things", params={"limit": 2, "cursor": p1["next_cursor"]}).json()
        assert [r["id"] for r in p2["items"]] == [3]
        assert p2["next_cursor"] is None

    def test_post_query_parity(self, client):
        get_body = client.get(
            "/v1/things", params={"select": "id,name", "where": "type==0", "shape": "object"}
        ).json()
        post_body = client.post(
            "/v1/things/query", json={"select": "id,name", "where": ["type==0"], "shape": "object"}
        ).json()
        assert get_body["items"] == post_body["items"]

    def test_malformed_where_is_400(self, client):
        resp = client.get("/v1/things", params={"where": "totally (broken"})
        assert resp.status_code == 400

    def test_malformed_select_is_400(self, client):
        resp = client.get("/v1/things", params={"where": "id==1", "select": "fields["})
        assert resp.status_code == 400

    def test_nested_where_with_columns_covered_select(self, client):
        # Regression: this combination hit the {id,name} columns fetcher whose
        # rows lack "fields", so the filter returned [] despite matches.
        body = client.get(
            "/v1/things",
            params={
                "select": "id,name",
                "where": "fields[].name==Front",
                "shape": "object",
            },
        ).json()
        assert [r["id"] for r in body["items"]] == [1, 3]

    def test_row_without_id_is_400_not_500(self, store, client):
        # Regression (P2): HTTPException(400) from make_id_getter must not be
        # swallowed into a 500 by the generic handler.
        store.rows.append({"name": "orphan"})
        resp = client.get("/v1/things")
        assert resp.status_code == 400

    @pytest.mark.parametrize("value", ["not an id", [], float("inf")])
    def test_invalid_id_is_400(self, store, client, value):
        store.rows.append({"id": value})
        assert client.get("/v1/things").status_code == 400

    def test_unexpected_id_conversion_failure_is_internal(self, store, client):
        class BrokenId:
            def __int__(self):
                raise RuntimeError("private failure")

        store.rows.append({"id": BrokenId()})
        response = client.get("/v1/things")
        assert response.status_code == 500
        assert "private failure" not in response.text

    def test_internal_error_hides_detail(self):
        caps = SourceCaps(
            fetch_all=lambda wants=None: (_ for _ in ()).throw(RuntimeError("secret internals"))
        )
        app = FastAPI()
        app.include_router(
            create_resource_routes(
                path="/v1/boom",
                caps=caps,
                row_model=ProjectedObject,
                resource_name="boom",
                resource_plural="booms",
                tag="Boom",
                permission_resource="notes",
            )
        )
        resp = TestClient(app, raise_server_exceptions=False).get("/v1/boom")
        assert resp.status_code == 500
        assert "secret internals" not in resp.text


class TestSearchParam:
    """The search tier over the HTTP surface, incl. GET/POST parity."""

    @pytest.fixture()
    def search_client(self, store):
        def find_ids(query):
            # Trivial stand-in for Anki search: "type0" -> the type==0 rows
            rows = store.rows if query != "type0" else [r for r in store.rows if r["type"] == 0]
            return [r["id"] for r in rows]

        caps = SourceCaps(
            indices=[IndexSpec(path=("id",), fetch_values=store.fetch_by_ids, coerce=_int_or_none)],
            search=SearchSpec(find_ids=find_ids, hydrate=store.fetch_by_ids),
        )
        app = FastAPI()
        app.include_router(
            create_resource_routes(
                path="/v1/things",
                caps=caps,
                row_model=ProjectedObject,
                id_getter=make_id_getter("id"),
                resource_name="thing",
                resource_plural="things",
                tag="Things",
                permission_resource="notes",
            )
        )
        return TestClient(app)

    def test_search_filters(self, search_client):
        body = search_client.get("/v1/things", params={"search": "type0"}).json()
        assert [r["id"] for r in body["items"]] == [1, 3]

    def test_search_is_a_prefilter_where_still_applies(self, search_client):
        # search enumerates candidate ids (a superset); the full where
        # predicate then runs on every hydrated row.
        body = search_client.get(
            "/v1/things", params=[("search", "type0"), ("where", "id==3")]
        ).json()
        assert [r["id"] for r in body["items"]] == [3]

    def test_bare_list_uses_scan(self, search_client):
        # No fetch_all on these caps: a plain GET still works via the scan tier
        body = search_client.get("/v1/things").json()
        assert [r["id"] for r in body["items"]] == [1, 2, 3]

    def test_get_post_parity(self, search_client):
        get_body = search_client.get(
            "/v1/things", params={"search": "type0", "select": "id,name", "shape": "object"}
        ).json()
        post_body = search_client.post(
            "/v1/things/query",
            json={"search": "type0", "select": "id,name", "shape": "object"},
        ).json()
        assert get_body["items"] == post_body["items"]

    def test_unsupported_search_is_400(self, client):
        # `client` fixture has no SearchSpec
        assert client.get("/v1/things", params={"search": "x"}).status_code == 400

    @pytest.mark.parametrize("method", ["GET", "POST"])
    def test_unfiltered_page_hydrates_in_bounded_chunks(self, method):
        # Hydration runs inside an op with a wall-clock timeout, so a big page
        # must not be fetched in one call - each slice needs its own budget.
        # The page itself must still come back whole and in order.
        rows = [{"id": i, "name": f"r{i}"} for i in range(1, 6002)]
        chunks = []

        def hydrate(ids, wants=None):
            chunks.append(len(ids))
            wanted = set(ids)
            return [r for r in rows if r["id"] in wanted]

        caps = SourceCaps(
            search=SearchSpec(find_ids=lambda q: [r["id"] for r in rows], hydrate=hydrate)
        )
        app = FastAPI()
        app.include_router(
            create_resource_routes(
                path="/v1/things",
                caps=caps,
                row_model=ProjectedObject,
                id_getter=make_id_getter("id"),
                resource_name="thing",
                resource_plural="things",
                tag="Things",
                permission_resource="notes",
            )
        )
        client = TestClient(app)
        response = (
            client.get("/v1/things", params={"limit": 6001})
            if method == "GET"
            else client.post("/v1/things/query", json={"limit": 6001})
        )
        assert response.status_code == 200
        body = response.json()

        assert [r["id"] for r in body["items"]] == list(range(1, 6002))
        assert body["next_cursor"] is None
        assert len(chunks) > 1 and max(chunks) <= HYDRATE_CHUNK

    def test_filter_scans_past_non_matching_rows(self, search_client):
        # Regression: filtering can't be pushed into the backend search, so a
        # naive "hydrate one page then filter" returned an empty page when the
        # first `limit` ids didn't match. The scan must keep going.
        body = search_client.get(
            "/v1/things", params={"limit": 1, "where": 'name=="Basic (typed)"'}
        ).json()
        assert [r["id"] for r in body["items"]] == [3]

    def test_filtered_page_fills_to_limit(self, search_client):
        body = search_client.get("/v1/things", params={"limit": 2, "where": "type==0"}).json()
        assert [r["id"] for r in body["items"]] == [1, 3]

    def test_a_match_anywhere_is_always_returned(self, search_client, store):
        # Hard guarantee: if a matching row exists ANYWHERE, it comes back -
        # no partial scans, no client-side retry loops. Bury the match far
        # past any batch boundary.
        for i in range(4, 400):
            store.rows.append({"id": i, "name": f"filler{i}", "type": 9, "fields": []})
        store.rows.append({"id": 9999, "name": "needle", "type": 7, "fields": []})
        body = search_client.get("/v1/things", params={"limit": 1, "where": "name==needle"}).json()
        assert [r["id"] for r in body["items"]] == [9999]

    def test_no_matches_returns_empty_without_cursor(self, search_client):
        body = search_client.get("/v1/things", params={"where": "name==Nonexistent"}).json()
        assert body["items"] == []
        assert body["next_cursor"] is None

    def test_filtered_pagination_walks_every_match(self, search_client):
        seen, cursor = [], None
        while True:
            params = {"limit": 1, "where": "type==0"}
            if cursor:
                params["cursor"] = cursor
            body = search_client.get("/v1/things", params=params).json()
            seen += [r["id"] for r in body["items"]]
            cursor = body["next_cursor"]
            if cursor is None:
                break
        assert seen == [1, 3]

    def test_cursor_walks_every_row(self, search_client):
        seen, cursor = [], None
        while True:
            params = {"limit": 1}
            if cursor:
                params["cursor"] = cursor
            body = search_client.get("/v1/things", params=params).json()
            seen += [r["id"] for r in body["items"]]
            cursor = body["next_cursor"]
            if cursor is None:
                break
        assert seen == [1, 2, 3]


class TestAvailabilityErrors:
    """M1 regression: Anki-busy / collection-closed surface as 503, not 500."""

    def _client(self, caps):
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(
            create_resource_routes(
                path="/v1/things",
                caps=caps,
                row_model=ProjectedObject,
                resource_name="thing",
                resource_plural="things",
                tag="Things",
                permission_resource="notes",
            )
        )
        return TestClient(app, raise_server_exceptions=False)

    def _raise(self, exc):
        def _f(*args, **kwargs):
            raise exc

        return _f

    def test_busy_read_is_503(self):
        client = self._client(SourceCaps(fetch_all=self._raise(AnkiBusyError())))
        resp = client.get("/v1/things")
        assert resp.status_code == 503
        assert "timed out" in resp.json()["detail"]
        assert resp.json()["reason"] == "busy"

    def test_unavailable_read_is_503(self):
        client = self._client(SourceCaps(fetch_all=self._raise(CollectionUnavailableError())))
        assert client.get("/v1/things").status_code == 503

    def test_unavailable_mutation_is_503(self):
        caps = SourceCaps(
            fetch_all=lambda wants=None: [],
            mutations=MutationCaps(create=self._raise(CollectionUnavailableError())),
        )
        resp = self._client(caps).post("/v1/things", json={"name": "x"})
        assert resp.status_code == 503
        assert resp.json()["reason"] == "closed"

    def test_busy_mutation_is_503(self):
        caps = SourceCaps(
            fetch_all=lambda wants=None: [],
            mutations=MutationCaps(create=self._raise(AnkiBusyError())),
        )
        assert self._client(caps).post("/v1/things", json={"name": "x"}).status_code == 503


class TestMutations:
    def test_create(self, client):
        resp = client.post("/v1/things", json={"name": "New"})
        assert resp.status_code == 201
        assert resp.json()["result"]["name"] == "New"

    def test_patch(self, client):
        resp = client.patch("/v1/things/2", json={"name": "Renamed"})
        assert resp.status_code == 200
        assert resp.json()["result"]["name"] == "Renamed"

    def test_patch_missing_is_404(self, client):
        assert client.patch("/v1/things/999", json={"name": "x"}).status_code == 404

    def test_delete(self, client):
        assert client.delete("/v1/things/3").json()["success"] is True

    def test_delete_missing_is_404(self, client):
        assert client.delete("/v1/things/999").status_code == 404


class TestSubresources:
    def test_field_create(self, client):
        resp = client.post("/v1/things/2/fields", json={"name": "Extra"})
        assert resp.status_code == 201
        names = [f["name"] for f in resp.json()["result"]["fields"]]
        assert names == ["Text", "Extra"]

    def test_field_patch(self, client):
        resp = client.patch("/v1/things/1/fields/Front", json={"ord": 5})
        assert resp.json()["result"]["fields"][0]["ord"] == 5

    def test_field_patch_missing_is_400(self, client):
        assert client.patch("/v1/things/1/fields/Nope", json={"ord": 5}).status_code == 400

    def test_field_delete(self, client):
        resp = client.delete("/v1/things/1/fields/Back")
        names = [f["name"] for f in resp.json()["result"]["fields"]]
        assert names == ["Front"]

    def test_field_reorder(self, client):
        resp = client.put("/v1/things/1/fields:order", json={"order": ["Back", "Front"]})
        names = [f["name"] for f in resp.json()["result"]["fields"]]
        assert names == ["Back", "Front"]

    def test_reorder_requires_order(self, client):
        assert client.put("/v1/things/1/fields:order", json={}).status_code == 400

    def test_missing_parent_is_404(self, client):
        assert client.post("/v1/things/999/fields", json={"name": "X"}).status_code == 404


class TestKeysetScan:
    """
    The scan tier with SearchSpec.page_ids: identical pages and cursors to
    the materialized path, but the full id list is never enumerated.
    """

    @pytest.fixture()
    def keyset(self, store):
        calls = {"find_ids": 0, "page_ids": 0}

        def find_ids(query):
            calls["find_ids"] += 1
            rows = store.rows if query != "type0" else [r for r in store.rows if r["type"] == 0]
            return [r["id"] for r in rows]

        def page_ids(after_key, limit):
            calls["page_ids"] += 1
            ids = sorted(r["id"] for r in store.rows)
            if after_key is not None:
                ids = [i for i in ids if i > after_key]
            return ids[:limit]

        caps = SourceCaps(
            search=SearchSpec(find_ids=find_ids, hydrate=store.fetch_by_ids, page_ids=page_ids)
        )
        app = FastAPI()
        app.include_router(
            create_resource_routes(
                path="/v1/things",
                caps=caps,
                row_model=ProjectedObject,
                id_getter=make_id_getter("id"),
                resource_name="thing",
                resource_plural="things",
                tag="Things",
                permission_resource="notes",
            )
        )
        return TestClient(app), calls

    def test_bare_listing_is_keyset_not_materialized(self, keyset):
        client, calls = keyset
        body = client.get("/v1/things").json()
        assert [r["id"] for r in body["items"]] == [1, 2, 3]
        assert calls["page_ids"] == 1
        assert calls["find_ids"] == 0

    def test_search_still_materializes(self, keyset):
        # Anki search has no keyset form; a real query keeps the old path.
        client, calls = keyset
        body = client.get("/v1/things", params={"search": "type0"}).json()
        assert [r["id"] for r in body["items"]] == [1, 3]
        assert calls["find_ids"] == 1
        assert calls["page_ids"] == 0

    def test_cursor_walks_every_row(self, keyset, store):
        for i in range(4, 11):
            store.rows.append({"id": i, "name": f"r{i}", "type": 0, "fields": []})
        client, calls = keyset
        seen, cursor = [], None
        while True:
            params = {"limit": 3}
            if cursor:
                params["cursor"] = cursor
            body = client.get("/v1/things", params=params).json()
            seen += [r["id"] for r in body["items"]]
            cursor = body["next_cursor"]
            if cursor is None:
                break
        assert seen == list(range(1, 11))
        assert calls["find_ids"] == 0

    def test_filtered_walk_finds_every_match(self, keyset):
        client, calls = keyset
        seen, cursor = [], None
        while True:
            params = {"limit": 1, "where": "type==0"}
            if cursor:
                params["cursor"] = cursor
            body = client.get("/v1/things", params=params).json()
            seen += [r["id"] for r in body["items"]]
            cursor = body["next_cursor"]
            if cursor is None:
                break
        assert seen == [1, 3]
        assert calls["find_ids"] == 0  # where-filtering rides keyset too

    def test_match_far_past_batch_boundaries(self, keyset, store):
        for i in range(4, 400):
            store.rows.append({"id": i, "name": f"filler{i}", "type": 9, "fields": []})
        store.rows.append({"id": 9999, "name": "needle", "type": 7, "fields": []})
        client, _calls = keyset
        body = client.get("/v1/things", params={"limit": 1, "where": "name==needle"}).json()
        assert [r["id"] for r in body["items"]] == [9999]

    def test_empty_store(self, keyset, store):
        store.rows.clear()
        client, _calls = keyset
        body = client.get("/v1/things").json()
        assert body["items"] == [] and body["next_cursor"] is None


class TestIdIndexPaging:
    def test_id_list_hydrates_a_page_not_everything(self):
        # `where=id in [600 ids]&limit=5` used to hydrate all 600 rows on
        # every page; the id values ARE row keys, so it pages like a scan.
        rows = [{"id": i, "name": f"r{i}", "type": 0, "fields": []} for i in range(1, 601)]
        hydrated = []

        def fetch(ids, wants=None):
            hydrated.append(len(ids))
            wanted = set(int(i) for i in ids)
            return [r for r in rows if r["id"] in wanted]

        caps = SourceCaps(
            indices=[IndexSpec(path=("id",), fetch_values=fetch, coerce=_int_or_none)]
        )
        app = FastAPI()
        app.include_router(
            create_resource_routes(
                path="/v1/things",
                caps=caps,
                row_model=ProjectedObject,
                id_getter=make_id_getter("id"),
                resource_name="thing",
                resource_plural="things",
                tag="Things",
                permission_resource="notes",
            )
        )
        client = TestClient(app)
        id_list = ",".join(str(i) for i in range(1, 601))

        p1 = client.get("/v1/things", params={"where": f"id in [{id_list}]", "limit": 5}).json()
        assert [r["id"] for r in p1["items"]] == [1, 2, 3, 4, 5]
        assert sum(hydrated) < 600  # nowhere near full materialization

        hydrated.clear()
        p2 = client.get(
            "/v1/things",
            params={"where": f"id in [{id_list}]", "limit": 5, "cursor": p1["next_cursor"]},
        ).json()
        assert [r["id"] for r in p2["items"]] == [6, 7, 8, 9, 10]
        assert sum(hydrated) < 600


class TestTwoPhaseHydrate:
    """A where-only scan builds expensive fields for the PAGE, not for every
    row the filter rejects."""

    def _app(self, rows, expensive_builds):
        def find_ids(query):
            return [r["id"] for r in rows]

        def hydrate(ids, wants=None):
            wanted = set(int(i) for i in ids)
            out = []
            for r in rows:
                if r["id"] not in wanted:
                    continue
                row = {"id": r["id"], "type": r["type"], "name": r["name"]}
                if wants is None or "question" in wants:
                    expensive_builds.append(r["id"])  # the costly derived field
                    row["question"] = f"Q{r['id']}"
                out.append(row)
            return out

        caps = SourceCaps(search=SearchSpec(find_ids=find_ids, hydrate=hydrate))
        app = FastAPI()
        app.include_router(
            create_resource_routes(
                path="/v1/things",
                caps=caps,
                row_model=ProjectedObject,
                id_getter=make_id_getter("id"),
                resource_name="thing",
                resource_plural="things",
                tag="Things",
                permission_resource="notes",
            )
        )
        return TestClient(app)

    def test_expensive_fields_built_only_for_survivors(self):
        rows = [
            {"id": i, "type": 7 if i in (150, 290) else 0, "name": f"r{i}"} for i in range(1, 301)
        ]
        builds = []
        client = self._app(rows, builds)
        body = client.get("/v1/things", params={"where": "type==7"}).json()
        # Full rows on the wire (the caller sent no select)...
        assert [(r["id"], r["question"]) for r in body["items"]] == [(150, "Q150"), (290, "Q290")]
        # ...but the expensive field was built only for the survivors.
        assert sorted(builds) == [150, 290]

    def test_select_path_stays_single_phase(self):
        rows = [{"id": i, "type": 0, "name": f"r{i}"} for i in range(1, 51)]
        builds = []
        client = self._app(rows, builds)
        body = client.get(
            "/v1/things", params={"where": "type==0", "select": "id,name", "shape": "object"}
        ).json()
        assert len(body["items"]) == 50
        assert builds == []  # narrow wants from select, no rehydrate

    def test_completeness_survives_two_phase(self):
        rows = [{"id": i, "type": 0, "name": f"r{i}"} for i in range(1, 400)]
        rows.append({"id": 9999, "type": 7, "name": "needle"})
        builds = []
        client = self._app(rows, builds)
        body = client.get("/v1/things", params={"where": "type==7", "limit": 1}).json()
        assert [r["id"] for r in body["items"]] == [9999]
        assert builds == [9999]
