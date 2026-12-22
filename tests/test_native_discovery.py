"""Native discovery reports the routes clients can call and their restrictions."""

import pytest
from access import key_required


def report(client, headers=None):
    response = client.get("/v1/capabilities", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_catalog_matches_native_openapi_and_excludes_compat(client):
    schema = client.get("/openapi.json").json()
    expected = {
        f"{method.upper()} {path}": operation["operationId"]
        for path, methods in schema["paths"].items()
        if path.startswith("/v1/")
        for method, operation in methods.items()
        if "operationId" in operation
    }
    data = report(client)
    assert {key: value["operation_id"] for key, value in data["operations"].items()} == expected
    assert "POST /" not in data["operations"]
    assert "GET /actions" not in data["operations"]
    assert "fsrs" not in data
    assert data["operations"]["GET /v1/notes"]["status"] == "available"


@pytest.mark.parametrize("enabled", [False, True])
def test_permissions_apply_to_the_operation_or_its_option(client, reset_settings, enabled):
    reset_settings.update(no_key_local_role="everything" if enabled else "default")
    page = {"Origin": "http://localhost"}  # programs on this computer have local_files (6.131)
    operations = report(client, page)["operations"]
    memory = operations["POST /v1/cards:set-memory-state"]
    assert memory["status"] == ("available" if enabled else "disabled")
    assert memory["setting"] == "permissions.memory_state"
    for key in (
        "POST /v1/media",
        "POST /v1/notes",
        "PATCH /v1/notes/{id}",
    ):  # every body that takes files
        assert operations[key]["status"] == "available"
        assert operations[key]["options"]["path"]["status"] == (
            "available" if enabled else "disabled"
        )
        assert operations[key]["options"]["path"]["setting"] == "permissions.local_files"
    if memory["options"]["cards[].decay"]["status"] != "unsupported":
        assert memory["options"]["cards[].decay"]["status"] == memory["status"]
    if not enabled:
        assert "does not allow memory_state" in memory["reason"]
        response = client.post(
            "/v1/media", json={"filename": "probe", "path": "/missing"}, headers=page
        )
        assert (
            response.status_code == 403
            and "does not allow local_files" in response.json()["detail"]
        )
        program = report(client)["operations"]["POST /v1/media"]["options"]["path"]
        assert program["status"] == "available"


def test_role_change_is_visible_without_restarting(client, reset_settings):
    assert report(client)["operations"]["POST /v1/cards:set-memory-state"]["status"] == "disabled"
    reset_settings.update(no_key_local_role="everything")
    assert report(client)["operations"]["POST /v1/cards:set-memory-state"]["status"] == "available"


def test_version_options_are_available_on_supported_anki(client, reset_settings):
    reset_settings.update(no_key_local_role="everything")
    operations = report(client)["operations"]
    decay = operations["POST /v1/cards:set-memory-state"]["options"]["cards[].decay"]
    assert decay["status"] == "available"
    retention = operations["PATCH /v1/decks/{id}"]["options"]["desired_retention"]
    assert retention["status"] == "available"


def test_discovery_does_not_expose_keys_or_change_collection(client, col, reset_settings):
    before = col.undo_status()
    reset_settings.update(
        **key_required("private-discovery-key"), cors_allowlist=["https://private-origin.test"]
    )
    response = client.get("/v1/capabilities", headers={"X-API-Key": "private-discovery-key"})
    assert response.status_code == 200, response.text
    assert "private-discovery-key" not in response.text
    assert "private-origin.test" not in response.text
    assert col.undo_status() == before
    assert client.get("/v1/capabilities").status_code == 401


def test_import_restrictions_are_in_the_same_report(client):
    expected = client.get("/v1/collection/import-options").json()["unsupported_options"]
    options = report(client)["operations"]["POST /v1/collection:import"]["options"]
    assert set(options) == set(expected)
    assert all(value["status"] == "unsupported" for value in options.values())


def test_capabilities_say_who_the_caller_was_taken_to_be(client):
    caller = client.get("/v1/capabilities").json()["caller"]
    assert caller == {
        "name": "No key, this computer",
        "role": "Default",
        "enabled": True,
        "key": "none",
        "this_computer": True,
        "host": "127.0.0.1",
    }


def test_health_and_capabilities_describe_the_caller_alike(client, reset_settings):
    # One shape in both (6.86), so an app can tell its key wasn't recognized from either.
    reset_settings.update(apps=[{"name": "Yomine", "key": "y" * 32, "role": "read_only"}])
    for headers in ({}, {"X-Api-Key": "y" * 32}, {"X-Api-Key": "not-a-key"}):
        health = client.get("/v1/health", headers=headers).json()["caller"]
        assert client.get("/v1/capabilities", headers=headers).json()["caller"] == health
    assert health["key"] == "unknown" and health["name"] == "No key, this computer"


def test_an_app_without_reads_still_gets_the_report(client, reset_settings):
    # The app that most needs to know what it's missing (backlog 6.62).
    reset_settings.update(
        roles={"writer": {"name": "Writer", "grants": ["write"]}}, no_key_local_role="writer"
    )
    response = client.get("/v1/capabilities")
    assert response.status_code == 200, response.text
    body = response.json()
    notes = body["operations"]["GET /v1/notes"]
    assert notes["status"] == "disabled" and notes["setting"] == "permissions.read:notes"
    assert body["operations"]["POST /v1/notes"]["status"] == "available"
    fsrs = body["features"]["fsrs_scheduling"]
    assert fsrs["status"] == "disabled" and fsrs["setting"] == "permissions.read:collection"
    for name, feature in body["features"].items():
        if name.startswith("addon_actions."):
            assert (
                feature["setting"] == "permissions.read:addons" and feature["status"] == "disabled"
            )
    assert body["caller"]["role"] == "Writer"
