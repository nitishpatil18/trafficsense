"""
prints fixed vs adaptive for each network that has benchmark logs, from the
files run_fixed.py and run_adaptive.py wrote.

    python src/signals/compare.py

these are single runs with sumo's default seed. for the spread over seeds and
over traffic levels see benchmark.py.
"""
import json

from simtools import HERE, improvement_pct

NETWORKS = {"synthetic junction": "", "real bengaluru junction": "_real"}


def load(controller, suffix):
    path = HERE / f"{controller}_log{suffix}.json"
    return json.loads(path.read_text())["summary"] if path.exists() else None


def row(label, fixed, adaptive, unit="s"):
    pct = improvement_pct(fixed, adaptive)
    print(f"{label:<20} fixed {fixed:>9.2f}{unit}  ->  adaptive {adaptive:>9.2f}{unit}   ({pct:+.1f}%)")


def main():
    shown = 0
    for name, suffix in NETWORKS.items():
        fixed, adaptive = load("fixed", suffix), load("adaptive", suffix)
        if not (fixed and adaptive):
            continue
        shown += 1
        print(f"\n=== {name} ({fixed.get('sumo_version', 'sumo version not recorded')}) ===")
        row("avg wait time", fixed["avg_wait_time_sec"], adaptive["avg_wait_time_sec"])
        row("avg travel time", fixed["avg_travel_time_sec"], adaptive["avg_travel_time_sec"])
        if "avg_depart_delay_sec" in fixed and "avg_depart_delay_sec" in adaptive:
            row("avg depart delay", fixed["avg_depart_delay_sec"], adaptive["avg_depart_delay_sec"])
        row("time to clear all", fixed["duration_sec"], adaptive["duration_sec"])
        print(f"{'trips completed':<20} fixed {fixed['completed_trips']:>9}   ->  adaptive {adaptive['completed_trips']:>9}")
    if not shown:
        raise SystemExit("no logs found. run run_fixed.py and run_adaptive.py first.")


if __name__ == "__main__":
    main()
