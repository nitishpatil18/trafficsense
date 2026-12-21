import pytest

from run_adaptive import split_axes
from simtools import improvement_pct, log_suffix, sumo_command, tripinfo_stats

TRIPINFO = """<tripinfos>
  <tripinfo id="a" waitingTime="10.0" duration="40.0" departDelay="0.0"/>
  <tripinfo id="b" waitingTime="30.0" duration="60.0" departDelay="4.0"/>
</tripinfos>
"""


def test_log_suffix_matches_committed_file_names():
    assert log_suffix("network") == ""
    assert log_suffix("network_real") == "_real"


def test_tripinfo_stats_averages(tmp_path):
    p = tmp_path / "t.xml"
    p.write_text(TRIPINFO)
    s = tripinfo_stats(p)
    assert s == {
        "completed_trips": 2,
        "avg_wait_time_sec": 20.0,
        "avg_travel_time_sec": 50.0,
        "avg_depart_delay_sec": 2.0,
    }


def test_tripinfo_stats_rejects_empty_run(tmp_path):
    p = tmp_path / "t.xml"
    p.write_text("<tripinfos/>")
    with pytest.raises(ValueError):
        tripinfo_stats(p)


def test_improvement_pct():
    assert improvement_pct(100.0, 75.0) == 25.0
    assert improvement_pct(100.0, 120.0) == -20.0   # adaptive worse shows as negative
    assert improvement_pct(0.0, 5.0) == 0.0


def test_sumo_command_only_adds_optional_flags_when_given(tmp_path):
    base = sumo_command("network", tmp_path / "t.xml")
    assert "--seed" not in base and "--route-files" not in base
    full = sumo_command("network", tmp_path / "t.xml", seed=7, route_file="r.rou.xml")
    assert full[full.index("--seed") + 1] == "7"
    assert full[full.index("--route-files") + 1] == "r.rou.xml"


def test_split_axes_groups_opposite_directions_together():
    headings = {"w2c": 0.0, "e2c": 180.0, "n2c": 270.0, "s2c": 90.0}
    a, b = split_axes(headings)
    assert sorted(a) == ["e2c", "w2c"]
    assert sorted(b) == ["n2c", "s2c"]


def test_split_axes_handles_wraparound_and_skew():
    # 350 and 10 are 20 degrees apart across north, so same axis
    a, b = split_axes({"x": 350.0, "y": 10.0, "z": 100.0})
    assert sorted(a) == ["x", "y"] and b == ["z"]


def test_split_axes_empty():
    assert split_axes({}) == ([], [])
