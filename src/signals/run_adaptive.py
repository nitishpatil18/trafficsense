"""
adaptive signal control: every second, end the current green if the other axis
has a clearly longer queue (see controllers.py). minimum green 10 s, maximum 50 s.
this is a queue-threshold rule, not webster's formula and not a learned policy.

    python src/signals/run_adaptive.py                      synthetic junction
    NETWORK=network_real python src/signals/run_adaptive.py real bengaluru junction
"""
import json
import math
import os
import tempfile
from pathlib import Path

import traci

from controllers import should_switch
from simtools import HERE, log_suffix, sumo_command, tripinfo_stats


def queue_on(edges):
    return sum(traci.edge.getLastStepHaltingNumber(e) for e in edges)


def split_axes(edge_headings):
    """group incoming edges into two perpendicular axes from their headings in degrees.

    the first edge's heading anchors axis A. an edge within 45 degrees of it, or
    within 45 degrees of exactly opposite, belongs to A. the rest are axis B.
    """
    if not edge_headings:
        return [], []
    anchor = next(iter(edge_headings.values()))
    axis_a, axis_b = [], []
    for edge, h in edge_headings.items():
        diff = abs(h - anchor) % 360
        if diff > 180:
            diff = 360 - diff
        if diff < 45 or diff > 135:
            axis_a.append(edge)
        else:
            axis_b.append(edge)
    return axis_a, axis_b


def discover_incoming_edges(tls_id):
    lanes = traci.trafficlight.getControlledLanes(tls_id)
    edge_headings = {}
    for lane in lanes:
        edge = traci.lane.getEdgeID(lane)
        if edge in edge_headings:
            continue
        shape = traci.lane.getShape(lane)
        if len(shape) < 2:
            continue
        (x1, y1), (x2, y2) = shape[-2], shape[-1]
        edge_headings[edge] = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 360
    return split_axes(edge_headings)


def run(network="network", seed=None, route_file=None, write_log=True, verbose=True):
    """run one adaptive simulation and return its summary dict (see run_fixed.run)."""
    suffix = log_suffix(network)
    if write_log:
        tripinfo = HERE / f"adaptive_tripinfo{suffix}.xml"
    else:
        tripinfo = Path(tempfile.mkstemp(suffix=".xml")[1])

    traci.start(sumo_command(network, tripinfo, seed, route_file))
    sumo_version = traci.getVersion()[1]

    # control the busiest light in the network (osm networks have unpredictable ids)
    all_tls = traci.trafficlight.getIDList()
    if not all_tls:
        traci.close()
        raise RuntimeError("no traffic light in network")
    tls_id = max(all_tls, key=lambda t: len(traci.trafficlight.getControlledLanes(t)))
    logic = traci.trafficlight.getAllProgramLogics(tls_id)[0]
    if verbose:
        print(f"controlling tls: {tls_id} (out of {len(all_tls)} tls in network)")
        for i, p in enumerate(logic.phases):
            print(f"  phase {i}: state={p.state} dur={p.duration}")

    axis_a_edges, axis_b_edges = discover_incoming_edges(tls_id)
    if not axis_a_edges or not axis_b_edges:
        traci.close()
        raise RuntimeError("could not split incoming edges into two axes")

    # which green phase serves which axis: count green signals per axis in each phase
    controlled_lanes = traci.trafficlight.getControlledLanes(tls_id)
    lane_axis = {}
    for lane in controlled_lanes:
        edge = traci.lane.getEdgeID(lane)
        if edge in axis_a_edges:
            lane_axis[lane] = "A"
        elif edge in axis_b_edges:
            lane_axis[lane] = "B"

    green_phases = []
    for i, p in enumerate(logic.phases):
        if "G" not in p.state and "g" not in p.state:
            continue
        a_green = b_green = 0
        for idx, ch in enumerate(p.state):
            if ch.lower() == "g" and idx < len(controlled_lanes):
                axis = lane_axis.get(controlled_lanes[idx])
                if axis == "A":
                    a_green += 1
                elif axis == "B":
                    b_green += 1
        green_phases.append((i, a_green, b_green))
    axis_a_phase = max(green_phases, key=lambda x: x[1] - x[2])[0]
    axis_b_phase = max(green_phases, key=lambda x: x[2] - x[1])[0]
    if verbose:
        print(f"axis A phase = {axis_a_phase}, axis B phase = {axis_b_phase}")

    timeline = []
    decision_log = []
    arrived = 0
    green_started = 0
    traci.trafficlight.setPhase(tls_id, axis_a_phase)

    step = 0
    while traci.simulation.getMinExpectedNumber() > 0:
        traci.simulationStep()
        step += 1

        a_q = queue_on(axis_a_edges)
        b_q = queue_on(axis_b_edges)
        arrived += traci.simulation.getArrivedNumber()
        phase_now = traci.trafficlight.getPhase(tls_id)
        timeline.append({"t": step, "phase": phase_now, "ns_q": a_q, "ew_q": b_q})

        # only act during green phases; yellows end on their own
        if phase_now in (axis_a_phase, axis_b_phase):
            is_a = phase_now == axis_a_phase
            my_q, other_q = (a_q, b_q) if is_a else (b_q, a_q)
            green_elapsed = step - green_started
            reason = should_switch(green_elapsed, my_q, other_q)
            if reason is not None:
                next_phase = phase_now + 1   # the yellow that follows this green
                traci.trafficlight.setPhase(tls_id, next_phase)
                decision_log.append({
                    "t": step, "from": phase_now, "to": next_phase,
                    "green_elapsed": green_elapsed,
                    "ns_q": a_q, "ew_q": b_q, "reason": reason,
                })

        # remember when each green began
        if step > 1:
            prev, cur = timeline[-2]["phase"], timeline[-1]["phase"]
            if cur in (axis_a_phase, axis_b_phase) and prev != cur:
                green_started = step

    traci.close()

    stats = tripinfo_stats(tripinfo)
    if not write_log:
        tripinfo.unlink(missing_ok=True)

    summary = {
        "controller": "adaptive",
        "duration_sec": step,
        "vehicles_arrived": arrived,
        "completed_trips": stats["completed_trips"],
        "avg_wait_time_sec": round(stats["avg_wait_time_sec"], 2),
        "avg_travel_time_sec": round(stats["avg_travel_time_sec"], 2),
        "avg_depart_delay_sec": round(stats["avg_depart_delay_sec"], 2),
        "switch_decisions": len(decision_log),
        "sumo_version": sumo_version,
    }
    if write_log:
        out = HERE / f"adaptive_log{suffix}.json"
        out.write_text(json.dumps({"summary": summary, "decisions": decision_log, "timeline": timeline}, indent=2))
        print(f"saved: {out}")
    return summary


if __name__ == "__main__":
    result = run(os.environ.get("NETWORK", "network"))
    print(json.dumps(result, indent=2))
