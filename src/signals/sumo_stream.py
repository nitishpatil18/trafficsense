"""
streaming sumo adaptive controller for the live dashboard. runs continuously and
exposes its state through a lock-protected dict. each "episode" is one 600 s
demand window on the synthetic junction; episodes restart in a loop.

the switching rule is the same one run_adaptive.py benchmarks (controllers.should_switch).
this file only handles the live parts: shared state, pacing and the preempt request.
"""
import threading
import time
from pathlib import Path
from typing import Optional

import traci

from controllers import should_switch

NETWORK_DIR = Path(__file__).parent / "network"
SUMOCFG = NETWORK_DIR / "simulation.sumocfg"

TLS_ID = "center"
NS_GREEN_PHASE = 0
EW_GREEN_PHASE = 2
GREEN_PHASES = (NS_GREEN_PHASE, EW_GREEN_PHASE)
PREEMPT_HOLD_SEC = 20
STEP_SLEEP_SEC = 0.1   # 10x faster than real time, so an episode takes about a minute

PHASE_NAME = {0: "NS_GREEN", 1: "NS_YELLOW", 2: "EW_GREEN", 3: "EW_YELLOW"}


def preempt_action(phase_now, target_phase):
    """what to do this step to serve a preempt request.

    returns ("hold", None) if the target green is showing, ("yellow", phase) if the
    other green is showing and should be ended now, or ("wait", None) during a yellow,
    which cannot be skipped. a yellow that leads to the wrong green is followed by one
    step of that green before the next call ends it, so the wrong direction can get a
    brief green. the sumo program is not rewritten to avoid that.
    """
    if phase_now == target_phase:
        return "hold", None
    if phase_now in GREEN_PHASES:
        return "yellow", phase_now + 1
    return "wait", None


class SumoStream:
    def __init__(self):
        self._state = {
            "running": False,
            "t": 0,
            "phase": 0,
            "phase_name": "NS_GREEN",
            "queue": {"n": 0, "s": 0, "e": 0, "w": 0},
            "queue_total": 0,
            "vehicles_active": 0,
            "vehicles_arrived": 0,
            "avg_wait_now_sec": 0.0,   # mean current waiting time of vehicles in the network
            "switch_decisions": 0,
            "preempt_active": False,
            "preempt_direction": None,
            "preempt_until_step": 0,
            "episode": 0,
        }
        self._preempt_request: Optional[str] = None   # "NS" | "EW"
        self._lock = threading.Lock()
        self._stop = False

    @property
    def state(self) -> dict:
        with self._lock:
            return dict(self._state)

    def request_preempt(self, direction: str):
        """external trigger (e.g. cv incident) requests emergency green."""
        with self._lock:
            self._preempt_request = direction.upper()

    def stop(self):
        self._stop = True

    def run_forever(self):
        episode = 0
        while not self._stop:
            episode += 1
            self._run_one_episode(episode)

    def _run_one_episode(self, episode: int):
        traci.start(["sumo", "-c", str(SUMOCFG), "--no-warnings", "true", "--no-step-log", "true"])
        arrived = 0
        with self._lock:
            self._state["running"] = True
            self._state["episode"] = episode
            self._state["vehicles_arrived"] = 0

        green_started = 0
        prev_phase = None
        switches = 0
        pending_target = None    # preempt requested but target green not showing yet
        preempt_until = 0
        preempt_dir = None

        try:
            step = 0
            while traci.simulation.getMinExpectedNumber() > 0 and not self._stop:
                traci.simulationStep()
                step += 1
                arrived += traci.simulation.getArrivedNumber()

                q_n = traci.edge.getLastStepHaltingNumber("n2c")
                q_s = traci.edge.getLastStepHaltingNumber("s2c")
                q_e = traci.edge.getLastStepHaltingNumber("e2c")
                q_w = traci.edge.getLastStepHaltingNumber("w2c")
                ns_q, ew_q = q_n + q_s, q_e + q_w

                vehs = traci.vehicle.getIDList()
                avg_wait = (sum(traci.vehicle.getWaitingTime(v) for v in vehs) / len(vehs)) if vehs else 0.0

                phase_now = traci.trafficlight.getPhase(TLS_ID)
                if phase_now in GREEN_PHASES and phase_now != prev_phase:
                    green_started = step

                # preempt: a new request replaces any pending one
                with self._lock:
                    req = self._preempt_request
                    self._preempt_request = None
                if req in ("NS", "EW"):
                    pending_target = req
                if pending_target:
                    target = NS_GREEN_PHASE if pending_target == "NS" else EW_GREEN_PHASE
                    action, nxt = preempt_action(phase_now, target)
                    if action == "yellow":
                        traci.trafficlight.setPhase(TLS_ID, nxt)
                    elif action == "hold":
                        # keep the target green up for the hold time, whatever the program had left
                        traci.trafficlight.setPhaseDuration(TLS_ID, PREEMPT_HOLD_SEC)
                        preempt_until = step + PREEMPT_HOLD_SEC
                        preempt_dir = pending_target
                        pending_target = None

                in_preempt = step < preempt_until

                # adaptive switching (skipped while a preempt is pending or held)
                if not in_preempt and not pending_target and phase_now in GREEN_PHASES:
                    is_ns = phase_now == NS_GREEN_PHASE
                    my_q, other_q = (ns_q, ew_q) if is_ns else (ew_q, ns_q)
                    if should_switch(step - green_started, my_q, other_q) is not None:
                        traci.trafficlight.setPhase(TLS_ID, phase_now + 1)
                        switches += 1

                prev_phase = phase_now
                phase_after = traci.trafficlight.getPhase(TLS_ID)

                with self._lock:
                    self._state.update({
                        "t": step,
                        "phase": phase_after,
                        "phase_name": PHASE_NAME.get(phase_after, "?"),
                        "queue": {"n": q_n, "s": q_s, "e": q_e, "w": q_w},
                        "queue_total": ns_q + ew_q,
                        "vehicles_active": len(vehs),
                        "vehicles_arrived": arrived,
                        "avg_wait_now_sec": round(avg_wait, 1),
                        "switch_decisions": switches,
                        "preempt_active": in_preempt or bool(pending_target),
                        "preempt_direction": (preempt_dir if in_preempt else pending_target),
                        "preempt_until_step": preempt_until if in_preempt else 0,
                    })

                time.sleep(STEP_SLEEP_SEC)

        finally:
            try:
                traci.close()
            except Exception:
                pass
            with self._lock:
                self._state["running"] = False
