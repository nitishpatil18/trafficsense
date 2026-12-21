"""helpers shared by the benchmark scripts."""
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).parent


def network_dir(network):
    return HERE / network


def log_suffix(network):
    """'network' -> '' and 'network_real' -> '_real', matching the committed log names."""
    return "" if network == "network" else f"_{network.replace('network_', '')}"


def sumo_command(network, tripinfo, seed=None, route_file=None):
    cmd = [
        "sumo", "-c", str(network_dir(network) / "simulation.sumocfg"),
        "--no-warnings", "true",
        "--tripinfo-output", str(tripinfo),
    ]
    if seed is not None:
        cmd += ["--seed", str(seed)]
    if route_file is not None:
        cmd += ["--route-files", str(route_file)]
    return cmd


def tripinfo_stats(path):
    """per-vehicle averages from sumo's tripinfo output.

    waiting time is time spent nearly stopped inside the network. depart delay
    is time spent waiting to enter it, because the entry edge was full. a
    jammed scenario shows up as a large depart delay.
    """
    trips = ET.parse(path).getroot().findall("tripinfo")
    n = len(trips)
    if n == 0:
        raise ValueError(f"no completed trips in {path}")
    return {
        "completed_trips": n,
        "avg_wait_time_sec": sum(float(t.get("waitingTime")) for t in trips) / n,
        "avg_travel_time_sec": sum(float(t.get("duration")) for t in trips) / n,
        "avg_depart_delay_sec": sum(float(t.get("departDelay")) for t in trips) / n,
    }


def improvement_pct(fixed, adaptive):
    """how much smaller the adaptive number is, in percent of the fixed one."""
    return (fixed - adaptive) / fixed * 100 if fixed > 0 else 0.0
