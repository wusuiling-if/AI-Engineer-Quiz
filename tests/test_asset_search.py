"""HTTP acceptance coverage; real auth, SQLite/FTS, mutation and CSV routes."""
import csv
import io
import json
import threading

import pytest
from fastapi.testclient import TestClient

from keepstack import db
from keepstack.app import app
from keepstack.config import config
from tests.catalog_data import create_catalog


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    for attr, path in {"data_dir": tmp_path, "db_path": tmp_path / "keepstack.db",
                       "blob_dir": tmp_path / "blobs", "thumb_dir": tmp_path / "thumbnails",
                       "cache_dir": tmp_path / "cache"}.items():
        monkeypatch.setattr(config, attr, path)
    monkeypatch.setattr(config, "ai_enabled", False)
    monkeypatch.setattr(config, "ocr_enabled", False)
    monkeypatch.setattr(db, "_local", threading.local())
    with TestClient(app) as client:
        cid, assets = create_catalog()
        login = client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["token"]
        yield client, cid, assets
    db.get_conn().close()


def params(cid, **extra):
    return {"q": "harbor", "collection_id": cid, "include_tags": ["APPROVED", "campaign", "approved"],
            "exclude_tags": ["internal", "internal"], "media_type": "image", **extra}


def exported(client, query):
    response = client.get("/api/assets/export.csv", params=query)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


@pytest.mark.parametrize("sort", ["oldest", "newest"])
def test_combination_stable_pages_and_full_export(catalog, sort):
    client, cid, assets = catalog
    expected = assets[:37] if sort == "oldest" else list(reversed(assets[:37]))
    ids = []
    for offset in range(0, 37, 12):
        result = client.get("/api/assets", params=params(cid, sort=sort, limit=12, offset=offset))
        assert result.status_code == 200, result.text
        data = result.json()
        assert data["total"] == 37
        ids.extend(a["uuid"] for a in data["items"])
    assert ids == [a["uuid"] for a in expected]
    assert len(set(ids)) == 37
    rows = exported(client, params(cid, sort=sort, limit=12, offset=24))
    assert [r["uuid"] for r in rows] == ids
    assert rows[0]["title"] == expected[0]["title"]
    assert rows[0]["description"] == expected[0]["description"]
    assert json.loads(rows[0]["tags"]) == ['approved', 'campaign', '中文, "标签"']
    assert set(rows[0]) >= {"uuid", "title", "description", "filename", "media_type", "tags", "created_at"}
    assert client.get("/api/assets", params=params(cid, offset=999)).json()["items"] == []


def test_exact_tags_conflicts_blank_and_special_inputs(catalog):
    client, cid, _ = catalog
    for overrides in ({"include_tags": ["approv"]}, {"exclude_tags": ["approved"]},
                      {"collection_id": 9999}, {"q": "' OR 1=1 --"}, {"q": '"() : * ,?!'}):
        query = params(cid, **overrides)
        assert client.get("/api/assets", params=query).json()["total"] == 0
        assert exported(client, query) == []
    query = params(cid, q="  \n ")
    assert client.get("/api/assets", params=query).json()["total"] == 38
    # Legacy single tag still combines correctly with keyword + collection.
    assert client.get("/api/assets", params={"q": "harbor", "tag": "approved", "collection_id": cid}).json()["total"] == 40


@pytest.mark.parametrize("invalid", [{"limit": 0}, {"limit": -1}, {"limit": 201},
                                      {"limit": "abc"}, {"offset": -1}, {"offset": "1.5"},
                                      {"sort": "bad"}, {"status": "deleted"}])
def test_invalid_parameters(catalog, invalid):
    client, _, _ = catalog
    assert client.get("/api/assets", params=invalid).status_code == 422


def test_export_requires_login(catalog):
    client, cid, _ = catalog
    client.headers.clear()
    for path in ("/api/assets", "/api/assets/export.csv"):
        assert client.get(path, params=params(cid)).status_code == 401


def test_mutations_refresh_keyword_tag_filters_and_export(catalog):
    client, cid, assets = catalog
    uuid = assets[0]["uuid"]
    assert client.patch(f"/api/assets/{uuid}", json={"title": "新标题 Beacon",
                        "description": '灯塔, "描述"\n更新'}).status_code == 200
    query = params(cid)
    assert client.get("/api/assets", params=query).json()["total"] == 36
    rows = exported(client, params(cid, q="beacon"))
    assert len(rows) == 1 and rows[0]["description"] == '灯塔, "描述"\n更新'
    assert client.post(f"/api/assets/{uuid}/tags", json={"name": "FreshTag"}).status_code == 200
    assert client.get("/api/assets", params=params(cid, q="freshtag")).json()["total"] == 1
    assert len(exported(client, params(cid, q="灯塔"))) == 1
    assert client.delete(f"/api/assets/{uuid}/tags/campaign").status_code == 200
    assert exported(client, params(cid, q="beacon")) == []
    assert client.get("/api/assets", params={"q": "campaign", "include_tags": ["freshtag"]}).json()["total"] == 0


def test_multiple_exclusions_and_complete_special_tag_name(catalog):
    client, cid, _ = catalog
    query = params(cid, include_tags=['中文, "标签"', "campaign"],
                   exclude_tags=["missing", "internal"])
    assert client.get("/api/assets", params=query).json()["total"] == 37
    assert len(exported(client, query)) == 37
    query["exclude_tags"] = ["missing", '中文, "标签"']
    assert client.get("/api/assets", params=query).json()["total"] == 0
    assert exported(client, query) == []
    for invalid in ({"sort": "bad"}, {"status": "deleted"}, {"mode": "semantic"}, {"collection_id": 0}):
        assert client.get("/api/assets/export.csv", params=invalid).status_code == 422


def test_untagged_upload_exports_empty_tag_array(catalog):
    client, _, _ = catalog
    upload = client.post("/api/assets", files={
        "files": ("untaggedregression.txt", b"Synthetic untagged asset", "text/plain")
    }, data={"run_ai": "false"})
    assert upload.status_code == 200
    uuid = upload.json()["created"][0]["uuid"]
    query = {"q": "untaggedregression", "exclude_tags": ["approved"]}
    result = client.get("/api/assets", params=query)
    assert result.status_code == 200
    assert [a["uuid"] for a in result.json()["items"]] == [uuid]
    rows = exported(client, query)
    assert len(rows) == 1 and rows[0]["uuid"] == uuid
    assert rows[0]["tags"] == "[]"
    assert exported(client, {**query, "include_tags": ["campaign"]}) == []


@pytest.mark.parametrize("sort", ["name", "largest"])
def test_other_sorts_break_ties_and_match_full_export(catalog, sort):
    from keepstack import ingest

    client, cid, assets = catalog
    conn = db.get_conn()
    for i, asset in enumerate(assets[:37]):
        asset.update(title=f"Harbor group {i % 4}", size=100 + i % 5)
        conn.execute("UPDATE assets SET title=?, size=? WHERE id=?",
                     (asset["title"], asset["size"], asset["id"]))
        ingest.reindex_fts(asset["id"])
    conn.commit()
    key = (lambda a: (a["title"], a["id"])) if sort == "name" else (lambda a: (-a["size"], -a["id"]))
    expected = [a["uuid"] for a in sorted(assets[:37], key=key)]
    actual = []
    for offset in range(0, 37, 12):
        response = client.get("/api/assets", params=params(cid, sort=sort, limit=12, offset=offset))
        assert response.status_code == 200
        assert response.json()["total"] == 37
        actual.extend(a["uuid"] for a in response.json()["items"])
    assert actual == expected
    assert len(set(actual)) == 37
    rows = exported(client, params(cid, sort=sort, limit=12, offset=24))
    assert [row["uuid"] for row in rows] == expected
