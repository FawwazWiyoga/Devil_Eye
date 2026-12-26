"""Tests for operator Kamera Pengawasan (watchlist), Vault storage/export, and AI navigation."""

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.core.explainable_ai import detect_navigation_actions
from backend.app.core.history_store import TrafficHistoryStore
from backend.app.main import create_app


def test_watchlist_and_vault_crud(tmp_path: Path) -> None:
    store = TrafficHistoryStore(tmp_path / "vault_test.db")
    added = store.add_watchlist(
        source_id="uk-jamcams-1",
        name="Piccadilly Circus",
        city="London",
        country="United Kingdom",
        resolution_type="mp4",
        resolved_stream_url="https://example.com/cam.mp4",
    )
    assert added["source_id"] == "uk-jamcams-1"
    assert len(store.list_watchlist()) == 1
    assert store.remove_watchlist("uk-jamcams-1") is True
    assert len(store.list_watchlist()) == 0

    rec_id = store.add_vault_record(
        title="Analisis Simpang Surya",
        category="analysis",
        source_id="diskominfo-solok-sry01",
        source_name="Simpang Surya 1",
        city="Kota Solok",
        country="Indonesia",
        status="Lancar",
        density_score=2.0,
        vehicle_count=2,
        weather_desc="Berawan",
        model_used="Qwen3-VL-8B-Instruct",
        summary="Jalan lancar.",
    )
    assert rec_id > 0
    items = store.list_vault(search="surya")
    assert len(items) == 1
    summary = store.get_vault_summary()
    assert summary["total_vault_records"] == 1
    assert summary["by_status"]["Lancar"] == 1
    assert store.delete_vault_record(rec_id) is True
    assert len(store.list_vault()) == 0


def test_ai_detects_system_navigation_actions() -> None:
    a1 = detect_navigation_actions("dimana menu kamera pengawasan dan watchlist")
    assert any(a["view"] == "watchlist" for a in a1)

    a2 = detect_navigation_actions("bagaimana cara ekspor data dari vault")
    assert any(a["view"] == "vault" for a in a2)

    a3 = detect_navigation_actions("buka peta dunia untuk ganti style satelit")
    assert any(a["view"] == "explore" and a["mode"] == "map" for a in a3)


def test_watchlist_and_vault_api_export() -> None:
    app = create_app()
    with TestClient(app) as client:
        wl_add = client.post(
            "/api/watchlist",
            json={
                "source_id": "smoke-wl-1",
                "name": "Smoke Cam",
                "city": "Padang",
                "country": "Indonesia",
            },
        )
        assert wl_add.status_code == 200
        wl_list = client.get("/api/watchlist")
        assert wl_list.status_code == 200
        assert any(i["source_id"] == "smoke-wl-1" for i in wl_list.json()["items"])
        client.delete("/api/watchlist/smoke-wl-1")

        v_add = client.post(
            "/api/vault",
            json={
                "title": "Smoke Vault Record",
                "city": "Padang",
                "status": "Lancar",
                "density_score": 1.5,
            },
        )
        assert v_add.status_code == 201
        rec_id = v_add.json()["id"]

        exp_json = client.get("/api/vault/export?fmt=json")
        assert exp_json.status_code == 200
        assert "Smoke Vault Record" in exp_json.text

        exp_csv = client.get("/api/vault/export?fmt=csv")
        assert exp_csv.status_code == 200
        assert "Smoke Vault Record" in exp_csv.text

        client.delete(f"/api/vault/{rec_id}")
