"""end-to-end runs against real sumo. skipped when sumo or traci are not installed."""
import shutil

import pytest

pytest.importorskip("traci")
if shutil.which("sumo") is None:
    pytest.skip("sumo binary not on PATH", allow_module_level=True)

import run_adaptive
import run_fixed


def test_fixed_run_is_deterministic_and_completes_all_trips():
    a = run_fixed.run("network", seed=3, write_log=False)
    b = run_fixed.run("network", seed=3, write_log=False)
    assert a == b
    assert a["completed_trips"] == a["vehicles_arrived"] > 0
    assert a["avg_wait_time_sec"] > 0


def test_adaptive_run_serves_the_same_demand():
    f = run_fixed.run("network", seed=3, write_log=False)
    a = run_adaptive.run("network", seed=3, write_log=False, verbose=False)
    assert a["completed_trips"] == f["completed_trips"]
    assert a["switch_decisions"] > 0
    assert a["controller"] == "adaptive" and f["controller"] == "fixed"


def test_write_log_false_leaves_no_files(tmp_path):
    import simtools
    before = {p.name for p in simtools.HERE.iterdir()}
    run_fixed.run("network", seed=1, write_log=False)
    assert {p.name for p in simtools.HERE.iterdir()} == before
