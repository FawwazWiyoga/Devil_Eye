"""FastAPI endpoint and static frontend smoke tests."""

from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_fastapi_serves_frontend_and_api_endpoints() -> None:
    app = create_app()
    with TestClient(app) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert "CCTV Vision" in home.text

        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        sources = client.get("/api/sources?province=Sumatera+Barat")
        assert sources.status_code == 200
        assert any(s["city"] == "Kota Solok" for s in sources.json())

        status = client.get("/api/status")
        assert status.status_code == 200
        assert "registry_summary" in status.json()

        cfg = client.post(
            "/api/detection/config",
            json={
                "detection_enabled": True,
                "confidence_threshold": 0.4,
                "iou_threshold": 0.5,
                "input_resolution": 480,
                "frame_interval": 2,
                "model_weights": "yolo11n.pt",
                "device": "cpu",
            },
        )
        assert cfg.status_code == 200
        assert cfg.json()["updated"] is True
