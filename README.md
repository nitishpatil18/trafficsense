# TrafficSense

a traffic management prototype with two parts on one backend and one dashboard: a computer-vision pipeline that counts vehicles, estimates their speed and flags incidents from video, and a sumo simulation that compares fixed-timer signal control against a simple adaptive rule.

[![ci](https://github.com/nitishpatil18/trafficsense/actions/workflows/ci.yml/badge.svg)](https://github.com/nitishpatil18/trafficsense/actions/workflows/ci.yml)

---

## results

the adaptive rule beats the fixed timer on average, but by much less and much less reliably than a single run suggests.

**synthetic 4-way junction, 10 sumo seeds** (same demand, different driver-behaviour noise, sumo 1.26.0):

| metric | adaptive vs fixed |
|---|---|
| average wait time | +23.1% mean, sd 19.1, range -16.7% to +47.8% |
| average travel time | +16.0% mean, sd 16.3 |

one of ten seeds made the adaptive controller worse. the +46.2% in the committed logs (`fixed_log.json`, `adaptive_log.json`) is a single run with sumo's default seed, the best case of that spread and not the typical one.

**real bengaluru junction (from openstreetmap), traffic level sweep, one seed each:**

| vehicles in 600 s | wait fixed → adaptive | change |
|---|---|---|
| 1200 | 1388.4 s → 1068.0 s | +23.1% |
| 600 | 15.1 s → 13.3 s | +11.7% |
| 300 | 2.7 s → 2.6 s | +2.2% |
| 150 | 1.7 s → 1.6 s | +9.8% |

read this with care:

- the 1200 vehicle scenario (the one behind the committed `+16.0%`) is oversaturated. average wait is about 20 minutes and vehicles queue outside the network before they can enter. it measures behaviour in gridlock, not normal traffic.
- at normal loads the waits are a few seconds for both controllers, so the percentages are large ratios of tiny numbers.
- the baseline is the program sumo's netconvert generates by default (42 s green per axis, 3 s yellow). it is not tuned to the demand, so it is a weak baseline.
- the numbers depend on the sumo version. the committed logs and the tables above come from sumo 1.26.0, the version pinned in `uv.lock`. the synthetic junction under sumo 1.29.0 gives +15.6% for the same single run.
- the sweep uses one seed per traffic level. treat it as a trend, not a measurement.

all results are saved with the sumo version in `src/signals/benchmark_seeds.json` and `benchmark_sweep.json`.

---

## what it does

| layer | what it does |
|---|---|
| perception | yolov8s detection, bytetrack ids, per-vehicle speed from pixel motion, directional counting across a line, rule-based incident flags (stopped, sudden brake) |
| control | sumo simulation of a signalised junction, fixed timer vs a queue-threshold adaptive controller |
| integration | a HIGH severity incident asks the signal for an emergency green on one axis (demo mapping, see limitations) |
| dashboard | live video, kpis, incident log, signal state, queue depth, and the benchmark comparison |

### the adaptive rule

it is a threshold rule, not webster's formula and not a learned policy. every second, on a green phase:

- end the green if it has run 50 s (maximum green), or
- end it if it has run at least 10 s (minimum green), the other axis has at least 3 halted vehicles, and the other axis has more than 1.5 times the halted vehicles of the axis that has green.

the rule lives in `src/signals/controllers.py` (`should_switch`) and is shared by the benchmark and the live dashboard.

---

## stack

- backend: python 3.11, fastapi, ultralytics (yolov8), opencv, eclipse-sumo and traci
- frontend: vite, react 18, tailwind css 3, recharts
- package management: uv (python), npm (node)
- runs on a laptop cpu, no gpu needed

---

## quick start

### setup

```bash
git clone https://github.com/nitishpatil18/trafficsense.git
cd trafficsense
uv sync
cd dashboard && npm install && cd ..
```

### video, weights and calibration

the video, weights and calibration are not in the repo.

1. put a traffic video at `data/videos/traffic_sample.mp4`. an overhead cctv-style clip works best.
2. weights: put `yolov8s.pt` in `models/`. if it is missing, ultralytics downloads `yolov8s.pt` on first start.
3. calibrate once:

```bash
uv run python src/detection/calibrate.py
```

a window opens. click two points on the road whose real distance you know and enter it in meters (a lane width is about 3.5), then click two points to draw the counting line. it writes `outputs/calibration.json`, which the server reads. to calibrate another clip: `--video path.mp4 --out path.json`.

### run the backend

```bash
PYTHONPATH=src/detection uv run uvicorn server:app --host 0.0.0.0 --port 8000
```

if the video or calibration is missing, the api still starts. `/health` and `/summary` then report the reason instead of waiting forever.

### run the dashboard

```bash
cd dashboard
npm run dev
```

open <http://localhost:5173>. the dashboard expects the api at `localhost:8000`.

---

## reproducing the benchmarks

sumo must match the pinned version to reproduce the committed numbers exactly (`uv sync` installs 1.26.0).

### single run (what the committed logs hold)

```bash
uv run python src/signals/run_fixed.py
uv run python src/signals/run_adaptive.py
uv run python src/signals/compare.py
```

for the real junction put `NETWORK=network_real` in front of the two run commands.

### spread over seeds, and traffic level sweep

```bash
uv run python src/signals/benchmark.py seeds           # synthetic junction, 10 seeds
uv run python src/signals/benchmark.py sweep           # real junction, 1200 / 600 / 300 / 150 vehicles
```

### regenerating the real junction demand

`network_real/routes.rou.xml` was made with sumo's `randomTrips.py` (demand seed 42). the command below regenerates the same file. run it from a scratch directory, because the tool also writes a `trips.trips.xml` into the current directory.

```bash
RANDOMTRIPS=$(uv run python -c "import os, sumo; print(os.path.join(sumo.SUMO_HOME, 'tools', 'randomTrips.py'))")
uv run python "$RANDOMTRIPS" \
  -n src/signals/network_real/intersection.net.xml \
  -e 600 -p 0.5 --fringe-factor 5 \
  --route-file src/signals/network_real/routes.rou.xml \
  --validate --seed 42
```

---

## tests

```bash
uv run pytest
```

the tests cover the switching rule, the incident detector, the benchmark helpers, calibration maths, the api (with the background workers off) and short end-to-end sumo runs. they do not need torch, a video or the dashboard. the end-to-end tests skip themselves when sumo is not installed. the vision pipeline itself (`pipeline_stream.py`) needs torch and a video, so it is not covered by tests.

ci runs the tests and builds the dashboard on every push.

---

## project structure

```
trafficsense/
├── src/
│   ├── detection/
│   │   ├── pipeline_stream.py    streaming yolov8 + bytetrack pipeline
│   │   ├── incidents.py          rule-based incident detector
│   │   ├── server.py             fastapi server (rest, websocket, mjpeg)
│   │   ├── calibrate.py          interactive calibration tool
│   │   └── pipeline.py           standalone offline pipeline
│   └── signals/
│       ├── controllers.py        the adaptive switching rule
│       ├── simtools.py           shared sumo helpers
│       ├── run_fixed.py          fixed-timer run
│       ├── run_adaptive.py       adaptive run
│       ├── benchmark.py          multi-seed and traffic-level benchmarks
│       ├── compare.py            prints the committed single-run comparison
│       ├── sumo_stream.py        live sumo runner for the dashboard
│       ├── network/              synthetic 4-way junction
│       └── network_real/         real bengaluru junction (osm)
├── dashboard/                    react frontend
├── tests/
├── data/videos/                  input videos (gitignored)
├── models/                       yolo weights (gitignored)
└── outputs/                      calibration and runtime files (gitignored)
```

`detect_video.py`, `track_video.py`, `speed_count.py` and `test_setup.py` in `src/detection/` are the earlier step-by-step scripts the pipeline was built from.

---

## api reference

| endpoint | method | purpose |
|---|---|---|
| `/health` | GET | api status and any pipeline start-up error |
| `/summary` | GET | current perception kpis (503 with a reason if the pipeline is not running) |
| `/events` | GET | recent incident events |
| `/frame.jpg` | GET | latest annotated frame |
| `/stream.mjpg` | GET | mjpeg video stream |
| `/ws/stream` | WS | live json updates |
| `/signal/state` | GET | live sumo phase, queues, switch count |
| `/signal/comparison` | GET | the committed single-run benchmark numbers |
| `/signal/preempt` | POST | request an emergency green (`direction=NS` or `EW`) |
| `/debug/fake_incident` | POST | inject a synthetic HIGH incident |

set `TRAFFICSENSE_WORKERS=0` to start the api without the vision and sumo threads.

---

## limitations

- detection quality was judged by eye on the test clip. no map was computed on labelled traffic data.
- speed uses one meters-per-pixel scalar, not a homography, so speeds away from the calibration spot are approximate.
- incident thresholds were tuned on one scene. severity is set when a drop first crosses the threshold, so a brake that builds over several frames is reported as MEDIUM.
- the cv to signal link is a demonstration. the video and the sumo junction are unrelated, and a HIGH incident in the left half of the frame asks for NS green while the right half asks for EW green. it is not tied to any real road geometry.
- the adaptive controller is a hand-written threshold rule on one junction. there is no learning and no coordination between junctions.
- the benchmark results are sensitive to the sumo version, the seed and the traffic level, as shown above.
- the dashboard does not use authentication and the api allows any origin. do not expose it on a public network.

---

## future work

- tune the fixed baseline (webster or a demand-matched cycle) so the comparison is fairer
- more seeds per traffic level, and several junctions
- homography camera calibration
- fine-tune yolov8s on indian road data
- rtsp/cctv ingestion
- a learned controller

---

## team

| name | usn |
|---|---|
| nitish patil | 1MS23CI079 |
| pramod mg | |
| satyan torushe | |

institution: ramaiah institute of technology, bengaluru
department: computer science engineering (ai & ml)
team code: CI39

---

## license

mit, see `LICENSE`. open-source dependencies keep their own licences (sumo is epl-2.0).

---

## acknowledgements

built on [eclipse sumo](https://eclipse.dev/sumo/), [ultralytics yolov8](https://github.com/ultralytics/ultralytics), [bytetrack](https://github.com/ifzhang/ByteTrack), [fastapi](https://fastapi.tiangolo.com), [react](https://react.dev), [tailwind css](https://tailwindcss.com) and [recharts](https://recharts.org).
