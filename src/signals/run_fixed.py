"""
baseline: fixed-time signal control, the program netconvert generates by default
(equal green for each axis, 42 s, plus 3 s yellow). runs sumo headless and
writes a summary and a per-second timeline.

    python src/signals/run_fixed.py                      synthetic junction
    NETWORK=network_real python src/signals/run_fixed.py real bengaluru junction
"""
import json
import os
import tempfile
from pathlib import Path

import traci

from simtools import HERE, log_suffix, sumo_command, tripinfo_stats


def run(network="network", seed=None, route_file=None, write_log=True):
    """run one fixed-time simulation and return its summary dict.

    write_log=True saves fixed_log*.json and fixed_tripinfo*.xml next to this
    file (the files the dashboard reads). False keeps nothing, for sweeps.
    """
    suffix = log_suffix(network)
    if write_log:
        tripinfo = HERE / f"fixed_tripinfo{suffix}.xml"
    else:
        tripinfo = Path(tempfile.mkstemp(suffix=".xml")[1])

    traci.start(sumo_command(network, tripinfo, seed, route_file))
    sumo_version = traci.getVersion()[1]

    timeline = []
    seen = set()
    arrived = 0
    step = 0
    while traci.simulation.getMinExpectedNumber() > 0:
        traci.simulationStep()
        step += 1
        arrived += traci.simulation.getArrivedNumber()
        if write_log:
            vehs = traci.vehicle.getIDList()
            seen.update(vehs)
            # halting = speed < 0.1 m/s; skip internal junction edges
            queue_total = sum(
                traci.edge.getLastStepHaltingNumber(e)
                for e in traci.edge.getIDList()
                if not e.startswith(":")
            )
            timeline.append({
                "t": step,
                "active": len(vehs),
                "arrived_cum": arrived,
                "queue": {"total": queue_total},
                "queue_total": queue_total,
            })
    traci.close()

    stats = tripinfo_stats(tripinfo)
    if not write_log:
        tripinfo.unlink(missing_ok=True)

    summary = {
        "controller": "fixed",
        "duration_sec": step,
        "vehicles_arrived": arrived,
        "avg_wait_time_sec": round(stats["avg_wait_time_sec"], 2),
        "avg_travel_time_sec": round(stats["avg_travel_time_sec"], 2),
        "avg_depart_delay_sec": round(stats["avg_depart_delay_sec"], 2),
        "completed_trips": stats["completed_trips"],
        "sumo_version": sumo_version,
    }
    if write_log:
        summary["unique_vehicles_seen"] = len(seen)
        summary["avg_active_vehicles"] = round(sum(t["active"] for t in timeline) / max(len(timeline), 1), 2)
        summary["avg_total_queue"] = round(sum(t["queue_total"] for t in timeline) / max(len(timeline), 1), 2)
        out = HERE / f"fixed_log{suffix}.json"
        out.write_text(json.dumps({"summary": summary, "timeline": timeline}, indent=2))
        print(f"saved: {out}")
    return summary


if __name__ == "__main__":
    result = run(os.environ.get("NETWORK", "network"))
    print(json.dumps(result, indent=2))
