"""
multi-seed benchmark of fixed-time vs adaptive control.

the single run behind the headline number uses one sumo seed, which hides how much
the result moves. this script repeats the comparison and reports mean and spread.

    python src/signals/benchmark.py seeds                 synthetic junction, seeds 1..10
    python src/signals/benchmark.py seeds --n 20
    python src/signals/benchmark.py sweep                 real junction, demand sweep
    python src/signals/benchmark.py sweep --periods 1 2 4

seeds: same committed demand, different sumo seeds (driver behaviour noise).
sweep: demand regenerated with randomTrips at several insertion periods
(period 0.5 s = 1200 vehicles in 600 s, the committed scenario). a larger period
means lighter traffic.

results go to benchmark_results.json together with the sumo version, because the
numbers change between sumo releases.
"""
import argparse
import json
import statistics as st
import subprocess
import sys
import tempfile
from pathlib import Path

import run_adaptive
import run_fixed
from simtools import HERE, improvement_pct, network_dir

METRICS = ("avg_wait_time_sec", "avg_travel_time_sec", "avg_depart_delay_sec", "duration_sec")


def pair(network, seed, route_file=None):
    f = run_fixed.run(network, seed=seed, route_file=route_file, write_log=False)
    a = run_adaptive.run(network, seed=seed, route_file=route_file, write_log=False, verbose=False)
    row = {"seed": seed, "sumo_version": f["sumo_version"]}
    for m in METRICS:
        row[f"fixed_{m}"] = f[m]
        row[f"adaptive_{m}"] = a[m]
    row["wait_improvement_pct"] = round(improvement_pct(f["avg_wait_time_sec"], a["avg_wait_time_sec"]), 2)
    row["travel_improvement_pct"] = round(improvement_pct(f["avg_travel_time_sec"], a["avg_travel_time_sec"]), 2)
    return row


def spread(values):
    """mean and sample standard deviation (0 for a single value)."""
    return st.mean(values), (st.stdev(values) if len(values) > 1 else 0.0)


def make_routes(network, period, out_dir, seed=42, end=600):
    """regenerate demand on a network with sumo's randomTrips and return the route file path."""
    import sumo  # eclipse-sumo package, gives SUMO_HOME
    tool = Path(sumo.SUMO_HOME) / "tools" / "randomTrips.py"
    net = network_dir(network) / "intersection.net.xml"
    routes = Path(out_dir) / f"routes_p{period}.rou.xml"
    # randomTrips writes trips.trips.xml into the current directory, so run it in out_dir
    subprocess.run(
        [sys.executable, str(tool), "-n", str(net), "-e", str(end), "-p", str(period),
         "--fringe-factor", "5", "--route-file", str(routes), "--validate", "--seed", str(seed)],
        cwd=out_dir, check=True, capture_output=True,
    )
    return routes


def cmd_seeds(args):
    rows = [pair("network", s) for s in range(1, args.n + 1)]
    for r in rows:
        print(f"seed {r['seed']:>2}: wait {r['fixed_avg_wait_time_sec']:>7.2f} -> {r['adaptive_avg_wait_time_sec']:>7.2f}  ({r['wait_improvement_pct']:+.1f}%)")
    w = [r["wait_improvement_pct"] for r in rows]
    t = [r["travel_improvement_pct"] for r in rows]
    wm, ws = spread(w)
    tm, ts = spread(t)
    print(f"\nwait time improvement:   {wm:+.1f}% +- {ws:.1f} (sd), min {min(w):+.1f}, max {max(w):+.1f}, n={len(w)}")
    print(f"travel time improvement: {tm:+.1f}% +- {ts:.1f} (sd)")
    print(f"sumo: {rows[0]['sumo_version']}")
    return {"mode": "seeds", "network": "network", "runs": rows,
            "wait_improvement_mean": round(wm, 2), "wait_improvement_sd": round(ws, 2),
            "travel_improvement_mean": round(tm, 2), "travel_improvement_sd": round(ts, 2)}


def cmd_sweep(args):
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for p in args.periods:
            routes = make_routes("network_real", p, tmp)
            r = pair("network_real", seed=1, route_file=routes)
            r["period_sec"] = p
            r["vehicles"] = int(600 / p)
            rows.append(r)
            print(f"period {p:>4}s ({r['vehicles']:>4} veh): wait {r['fixed_avg_wait_time_sec']:>8.2f} -> "
                  f"{r['adaptive_avg_wait_time_sec']:>8.2f} ({r['wait_improvement_pct']:+.1f}%), "
                  f"depart delay {r['fixed_avg_depart_delay_sec']:.1f} -> {r['adaptive_avg_depart_delay_sec']:.1f}")
    print(f"sumo: {rows[0]['sumo_version']}")
    return {"mode": "sweep", "network": "network_real", "runs": rows}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seeds")
    s.add_argument("--n", type=int, default=10)
    w = sub.add_parser("sweep")
    w.add_argument("--periods", type=float, nargs="+", default=[0.5, 1, 2, 4])
    args = ap.parse_args()

    result = cmd_seeds(args) if args.cmd == "seeds" else cmd_sweep(args)
    out = HERE / f"benchmark_{args.cmd}.json"
    out.write_text(json.dumps(result, indent=2))
    print(f"saved: {out}")


if __name__ == "__main__":
    main()
