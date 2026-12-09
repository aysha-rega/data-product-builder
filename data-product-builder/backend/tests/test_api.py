import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import Settings


@pytest.fixture
def client(tmp_path):
    settings = Settings(platform="local", database_url=f"sqlite:///{tmp_path / 'api.db'}", catalog_source="sample",
                        dev_user="ana@example.com", frontend_dist=tmp_path / "no-dist")
    return TestClient(create_app(settings))


def test_health_and_me(client):
    assert client.get("/api/health").json()["ok"] is True
    assert client.get("/api/me").json() == {"email": "ana@example.com", "org": "GEA"}


def test_create_list_get_history(client):
    created = client.post("/api/requests", json={"title": "Recordable incidents per site"})
    assert created.status_code == 201 and created.json()["state"] == "DRAFT"
    request_id = created.json()["id"]
    assert [r["id"] for r in client.get("/api/requests").json()] == [request_id]
    one = client.get(f"/api/requests/{request_id}").json()
    assert "details_complete" in one["allowed_events"]
    assert [e["type"] for e in client.get(f"/api/requests/{request_id}/history").json()] == ["created"]


def test_title_is_validated(client):
    assert client.post("/api/requests", json={"title": "x"}).status_code == 422


def test_unknown_request_is_404(client):
    assert client.get("/api/requests/nope").status_code == 404
    assert client.get("/api/requests/nope/history").status_code == 404


def test_catalog_pickers_walk_down_to_columns(client):
    assert [c["name"] for c in client.get("/api/catalog/catalogs").json()] == ["gea_dev", "hse_dev"]
    assert [s["name"] for s in client.get("/api/catalog/schemas", params={"catalog": "hse_dev"}).json()] == [
        "bronze", "silver", "gold"]
    tables = client.get("/api/catalog/tables", params={"catalog": "hse_dev", "schema": "silver"}).json()
    assert "slv_hse_incidents" in [t["name"] for t in tables]
    table = client.get("/api/catalog/table", params={"catalog": "hse_dev", "schema": "silver",
                                                     "name": "slv_hse_incidents"}).json()
    assert table["full_name"] == "hse_dev.silver.slv_hse_incidents"
    assert [c["name"] for c in table["columns"] if c["pii"]] == ["reported_by"]


def test_catalog_refuses_unknown_and_odd_names(client):
    assert client.get("/api/catalog/schemas", params={"catalog": "nope"}).status_code == 404
    assert client.get("/api/catalog/schemas", params={"catalog": "a; drop table x"}).status_code == 404


def test_in_memory_is_the_default_and_works(tmp_path):
    settings = Settings(platform="local", catalog_source="sample", frontend_dist=tmp_path / "no-dist")
    assert settings.in_memory
    client = TestClient(create_app(settings))
    request_id = client.post("/api/requests", json={"title": "TRIR per site"}).json()["id"]
    assert client.get(f"/api/requests/{request_id}").json()["state"] == "DRAFT"


def test_an_unknown_database_is_refused(tmp_path):
    with pytest.raises(ValueError):
        create_app(Settings(database_url="mysql://x", frontend_dist=tmp_path / "no-dist"))


def test_on_databricks_a_signed_in_user_is_required(tmp_path):
    client = TestClient(create_app(Settings(platform="databricks", catalog_source="sample",
                                            frontend_dist=tmp_path / "no-dist")))
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers={"x-forwarded-email": "ana@example.com"}).json() == {"email": "ana@example.com", "org": "GEA"}


def test_folders_filing_and_deleting_from_the_list(client):
    first = client.post("/api/requests", json={"title": "TRIR per site"}).json()
    second = client.post("/api/requests", json={"title": "LTIFR per site"}).json()
    folder = client.post("/api/folders", json={"name": "Safety KPIs"}).json()
    assert client.put(f"/api/requests/{first['id']}/folder", json={"folder_id": folder["id"]}).status_code == 204
    listed = {r["id"]: r for r in client.get("/api/requests").json()}
    assert listed[first["id"]]["folder_id"] == folder["id"] and listed[second["id"]]["folder_id"] is None
    assert client.patch(f"/api/folders/{folder['id']}", json={"name": "HSE"}).status_code == 204
    assert client.get("/api/folders").json()[0]["name"] == "HSE"
    assert client.delete(f"/api/requests/{second['id']}").status_code == 204
    assert second["id"] not in {r["id"] for r in client.get("/api/requests").json()}
    assert client.get(f"/api/requests/{second['id']}").json()["state"] == "ABANDONED"   # closed, history kept
    assert client.delete(f"/api/folders/{folder['id']}").status_code == 204
    assert client.get("/api/requests").json()[0]["folder_id"] is None
    assert client.put(f"/api/requests/{first['id']}/folder", json={"folder_id": "nope"}).status_code == 404
