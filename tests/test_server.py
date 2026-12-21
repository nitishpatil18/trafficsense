import pytest
from fastapi.testclient import TestClient

import server
from sumo_stream import SumoStream, preempt_action


@pytest.fixture()
def client():
    # no `with`: that would run the lifespan, and workers are off anyway
    return TestClient(server.app)


def test_direction_mapping_uses_frame_width():
    assert server.direction_for_x(100, 1280) == "NS"
    assert server.direction_for_x(900, 1280) == "EW"
    assert server.direction_for_x(700, 1920) == "NS"   # a hardcoded 640 would say EW
    assert server.direction_for_x(960, 1920) == "EW"


def test_workers_are_off_under_test():
    assert server.workers_enabled() is False


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["workers_enabled"] is False


def test_summary_warming_up_without_pipeline(client, monkeypatch):
    monkeypatch.setattr(server, "current", None)
    monkeypatch.setattr(server, "pipeline_error", None)
    r = client.get("/summary")
    assert r.status_code == 503
    assert r.json()["status"] == "warming_up"


def test_summary_shows_pipeline_error(client, monkeypatch):
    monkeypatch.setattr(server, "current", None)
    monkeypatch.setattr(server, "pipeline_error", "FileNotFoundError: outputs/calibration.json not found")
    r = client.get("/summary")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "error"
    assert "calibration.json" in body["detail"]
    assert client.get("/health").json()["status"] == "error"


def test_events_starts_empty(client, monkeypatch):
    monkeypatch.setattr(server, "events_log", [])
    assert client.get("/events").json() == []


def test_preempt_validates_direction(client, monkeypatch):
    seen = []
    monkeypatch.setattr(server.sumo, "request_preempt", seen.append)
    assert client.post("/signal/preempt", params={"direction": "up"}).status_code == 400
    r = client.post("/signal/preempt", params={"direction": "ew"})
    assert r.status_code == 200 and r.json() == {"requested": "EW"}
    assert seen == ["EW"]


def test_fake_incident_logs_and_requests_preempt(client, monkeypatch):
    seen = []
    monkeypatch.setattr(server, "events_log", [])
    monkeypatch.setattr(server.sumo, "request_preempt", seen.append)
    r = client.post("/debug/fake_incident", params={"direction": "NS"})
    assert r.status_code == 200
    assert seen == ["NS"]
    assert len(client.get("/events").json()) == 1
    # the fake incident's position must map back to the direction that was asked for
    pos = r.json()["injected"]["position"]
    assert server.direction_for_x(pos[0], server.frame_width) == "NS"


def test_fake_incident_ew_maps_back_to_ew(client, monkeypatch):
    monkeypatch.setattr(server, "events_log", [])
    monkeypatch.setattr(server.sumo, "request_preempt", lambda d: None)
    pos = client.post("/debug/fake_incident", params={"direction": "EW"}).json()["injected"]["position"]
    assert server.direction_for_x(pos[0], server.frame_width) == "EW"


def test_signal_comparison_reads_committed_benchmarks(client):
    r = client.get("/signal/comparison")
    assert r.status_code == 200
    body = r.json()
    assert "synthetic" in body and "bengaluru" in body
    for key in ("synthetic", "bengaluru"):
        pair = body[key]
        assert pair["adaptive"]["avg_wait_time_sec"] < pair["fixed"]["avg_wait_time_sec"]
        expected = (pair["fixed"]["avg_wait_time_sec"] - pair["adaptive"]["avg_wait_time_sec"]) \
            / pair["fixed"]["avg_wait_time_sec"] * 100
        assert pair["wait_improvement_pct"] == pytest.approx(expected, abs=0.06)


def test_signal_state_has_fields_the_dashboard_reads(client):
    s = client.get("/signal/state").json()
    for key in ("running", "t", "phase_name", "queue", "queue_total", "switch_decisions",
                "preempt_active", "episode"):
        assert key in s
    assert set(s["queue"]) == {"n", "s", "e", "w"}


def test_preempt_request_is_uppercased_and_stored():
    s = SumoStream()
    s.request_preempt("ns")
    assert s._preempt_request == "NS"


def test_preempt_action():
    assert preempt_action(0, 0) == ("hold", None)       # target green already showing
    assert preempt_action(2, 0) == ("yellow", 3)        # EW green showing, want NS: end it
    assert preempt_action(0, 2) == ("yellow", 1)        # NS green showing, want EW
    assert preempt_action(1, 2) == ("wait", None)       # yellows cannot be skipped
    assert preempt_action(3, 0) == ("wait", None)


def test_missing_inputs_become_a_visible_pipeline_error(client, monkeypatch, tmp_path):
    monkeypatch.setattr(server, "current", None)
    monkeypatch.setattr(server, "pipeline_error", None)
    monkeypatch.setattr(server, "ROOT", tmp_path)
    monkeypatch.setattr(server, "VIDEO", tmp_path / "data/videos/traffic_sample.mp4")
    monkeypatch.setattr(server, "CALIB", tmp_path / "outputs/calibration.json")
    server._pipeline_thread()   # runs inline; must not raise
    body = client.get("/summary").json()
    assert body["status"] == "error"
    assert "traffic_sample.mp4" in body["detail"]
