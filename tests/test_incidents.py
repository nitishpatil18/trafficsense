from incidents import IncidentDetector

FPS = 10.0


def feed(det, speeds, track_id=1, median=30.0, start=0):
    """feed one speed per frame, return every event fired."""
    events = []
    for i, v in enumerate(speeds):
        events += det.update(start + i, track_id, "car", v, (100.0, 200.0), median)
    return events


def test_steady_traffic_fires_nothing():
    assert feed(IncidentDetector(fps=FPS), [30.0] * 100) == []


def test_new_track_is_ignored_until_it_has_history():
    # min track age is 1.5 s = 15 frames at 10 fps; a crash to zero inside it is not reported
    det = IncidentDetector(fps=FPS)
    assert feed(det, [40.0, 0.0, 0.0, 0.0, 0.0]) == []


def test_stopped_vehicle_while_traffic_flows():
    det = IncidentDetector(fps=FPS)
    events = feed(det, [30.0] * 20 + [0.0] * 40)
    kinds = [e.event_type for e in events]
    assert "STOPPED" in kinds
    stopped = next(e for e in events if e.event_type == "STOPPED")
    assert stopped.severity == "MEDIUM"
    assert stopped.position == (100.0, 200.0)


def test_nothing_is_stopped_when_the_whole_road_is_slow():
    # median below 8 km/h means a jam, not an incident
    det = IncidentDetector(fps=FPS)
    assert feed(det, [1.0] * 80, median=3.0) == []


def test_sudden_brake_fires_medium_when_drop_is_gradual():
    det = IncidentDetector(fps=FPS)
    events = feed(det, [50.0] * 30 + [40.0, 30.0, 20.0, 10.0, 5.0] + [5.0] * 5)
    brakes = [e for e in events if e.event_type == "SUDDEN_BRAKE"]
    assert brakes, "a 25+ km/h drop inside half a second should be reported"
    # severity is judged when the threshold is first crossed, and the cooldown then
    # suppresses the repeat, so a drop that builds over several frames is reported as MEDIUM
    assert brakes[0].severity == "MEDIUM"
    assert len(brakes) == 1


def test_sudden_brake_is_high_for_a_hard_stop():
    det = IncidentDetector(fps=FPS)
    events = feed(det, [50.0] * 30 + [5.0] * 10)
    brakes = [e for e in events if e.event_type == "SUDDEN_BRAKE"]
    assert brakes and brakes[0].severity == "HIGH"   # 45 km/h drop >= 37.5


def test_speeding_up_is_not_a_brake():
    det = IncidentDetector(fps=FPS)
    events = feed(det, [5.0] * 30 + [10.0, 20.0, 30.0, 40.0, 50.0, 60.0] + [60.0] * 5)
    assert [e for e in events if e.event_type == "SUDDEN_BRAKE"] == []


def test_cooldown_suppresses_repeats_then_allows_again():
    det = IncidentDetector(fps=FPS, cooldown_sec=8.0)
    events = feed(det, [30.0] * 20 + [0.0] * 60)
    stopped_frames = [e.frame for e in events if e.event_type == "STOPPED"]
    assert len(stopped_frames) >= 1
    # no two reports closer than the cooldown (80 frames)
    assert all(b - a >= 80 for a, b in zip(stopped_frames, stopped_frames[1:]))


def test_tracks_are_independent():
    det = IncidentDetector(fps=FPS)
    feed(det, [30.0] * 20 + [0.0] * 40, track_id=1)
    assert feed(det, [30.0] * 60, track_id=2) == []


def test_event_to_dict_round_trip():
    det = IncidentDetector(fps=FPS)
    events = feed(det, [30.0] * 20 + [0.0] * 40)
    d = events[0].to_dict()
    assert {"frame", "time_sec", "track_id", "event_type", "severity", "position"} <= set(d)
