import pytest
from test_v1_collection import rpc, seed

SITE = {"Origin": "http://localhost"}
EXTENSION = {"Origin": "chrome-extension://abcdefghijklmnop"}
LOGSEQ_DESKTOP = {"Origin": "lsp://logseq.io"}
KEY = "k" * 32
BACKUP = "./LogseqAnkiSync-Backup-1766400000000_JP.apkg"


def request(client, action, **params):
    body = {"action": action, "version": 6, "params": params}
    return {**body, "key": KEY} if "Authorization" in client.headers else body


def act(client, action, headers, **params):
    return client.post("/", json=request(client, action, **params), headers=headers).json()


@pytest.fixture()
def other_device(client, reset_settings):
    from fastapi.testclient import TestClient

    from tsunagi.app import app

    reset_settings.update(apps=[{"name": "Phone", "key": KEY, "role": "default"}])
    # Not entered: `client` already runs the app's startup.
    return TestClient(
        app,
        base_url="http://127.0.0.1",
        client=("192.168.1.20", 50000),
        headers={"Authorization": f"Bearer {KEY}"},
    )


@pytest.fixture(params=["website", "extension", "other device"])
def outsider(request, client, other_device):
    return {
        "website": (client, SITE),
        "extension": (client, EXTENSION),
        "other device": (other_device, {}),
    }[request.param]


def test_an_outsider_cannot_export_over_a_file(client, outsider, tmp_path):
    caller, headers = outsider
    seed(client)
    mine = tmp_path / "mine.apkg"
    mine.write_bytes(b"keep me")

    answer = act(caller, "exportPackage", headers, deck="JP", path=str(mine))
    assert answer["result"] is None and "does not allow local_files" in answer["error"]
    inner = request(caller, "exportPackage", deck="JP", path=str(mine))
    (nested,) = act(caller, "multi", headers, actions=[inner])["result"]
    assert "does not allow local_files" in nested["error"]
    native = caller.post(
        "/v1/collection:export", json={"deck_name": "JP", "path": str(mine)}, headers=headers
    )
    assert native.status_code == 403 and "does not allow local_files" in native.json()["detail"]
    assert mine.read_bytes() == b"keep me"


def test_an_outsider_cannot_import_a_file(client, col, outsider, tmp_path):
    caller, headers = outsider
    seed(client)
    path = str(tmp_path / "jp.apkg")
    assert rpc(client, "exportPackage", {"deck": "JP", "path": path})["result"] is True
    col.remove_notes(col.find_notes("deck:JP"))

    answer = act(caller, "importPackage", headers, path=path)
    assert answer["result"] is None and "does not allow local_files" in answer["error"]
    native = caller.post("/v1/collection:import", json={"path": path}, headers=headers)
    assert native.status_code == 403 and "does not allow local_files" in native.json()["detail"]
    assert col.note_count() == 0


def test_an_outsider_can_export_a_new_package_without_a_folder(
    client, outsider, tmp_path, monkeypatch
):
    caller, headers = outsider
    monkeypatch.chdir(tmp_path)
    seed(client)
    export = {"deck": "JP", "path": BACKUP, "includeSched": True}
    assert act(caller, "exportPackage", headers, **export) == {"result": True, "error": None}
    saved = (tmp_path / BACKUP).read_bytes()
    assert saved
    assert "local_files" in act(caller, "exportPackage", headers, **export)["error"]
    assert (tmp_path / BACKUP).read_bytes() == saved


@pytest.mark.parametrize(
    "path",
    [
        "../out.apkg",
        "sub/out.apkg",
        "sub\\out.apkg",
        "C:out.apkg",
        "notes.txt:out.apkg",
        "\\\\server\\share\\out.apkg",
        "out.bat",
        ".",
        "",
        None,
        ["out.apkg"],
    ],
)
def test_a_website_can_name_no_other_path(client, tmp_path, monkeypatch, path):
    (tmp_path / "work" / "sub").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "work")
    seed(client)
    before = sorted(tmp_path.rglob("*"))
    assert "local_files" in act(client, "exportPackage", SITE, deck="JP", path=path)["error"]
    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.parametrize(
    "headers, role",
    [({}, "default"), (LOGSEQ_DESKTOP, "default"), (SITE, "everything")],
    ids=["MeguLit", "Logseq desktop", "website allowed to use files"],
)
def test_allowed_callers_export_over_and_import_any_file(
    client, col, reset_settings, tmp_path, headers, role
):
    reset_settings.update(
        no_key_local_role=role, cors_allowlist=["http://localhost", LOGSEQ_DESKTOP["Origin"]]
    )
    seed(client)
    path = tmp_path / "jp.apkg"
    path.write_bytes(b"old")
    native = client.post(
        "/v1/collection:export", json={"deck_name": "JP", "path": str(path)}, headers=headers
    )
    assert native.status_code == 200 and path.stat().st_size > 3
    # Last, because AnkiConnect's import on Anki 26.08 reads only the older format it writes.
    assert act(client, "exportPackage", headers, deck="JP", path=str(path))["result"] is True
    col.remove_notes(col.find_notes("deck:JP"))
    assert act(client, "importPackage", headers, path=str(path)) == {"result": True, "error": None}
    assert len(col.find_notes("deck:JP")) == 2
    imported = client.post("/v1/collection:import", json={"path": str(path)}, headers=headers)
    assert imported.status_code == 200


@pytest.mark.parametrize("granted, works", [("write:notes", False), ("write:note_types", True)])
def test_replacing_text_in_templates_needs_note_types(client, col, reset_settings, granted, works):
    reset_settings.update(
        roles={"one": {"name": "One", "grants": [granted]}}, no_key_local_role="one"
    )
    params = {"modelName": "Basic", "findText": "{{Front}}", "replaceText": "{{Back}}"}
    answer = rpc(
        client, "findAndReplaceInModels", {**params, "front": True, "back": False, "css": False}
    )
    native = client.post(
        "/v1/note-types:find-replace",
        json={"note_type_name": "Basic", "find": "{{Back}}", "replace": "{{Front}}"},
    )
    if works:
        assert answer == {"result": 1, "error": None} and native.status_code == 200
    else:
        assert "does not allow write:note_types" in answer["error"]
        assert native.status_code == 403
        assert col.models.by_name("Basic")["tmpls"][0]["qfmt"] == "{{Front}}"
