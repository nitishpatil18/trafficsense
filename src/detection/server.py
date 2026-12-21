"""
fastapi server: runs the vision pipeline and the sumo controller in background
threads and exposes a rest, websocket and mjpeg api.

set TRAFFICSENSE_WORKERS=0 to start the api without the background threads. the
tests do this, so they need neither torch, a video, nor sumo.
"""
import asyncio
import json
import os
import sys
import time
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Thread, Lock

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, JSONResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "signals"))
from sumo_stream import SumoStream

ROOT = Path(__file__).resolve().parents[2]
VIDEO = ROOT / "data/videos/traffic_sample.mp4"
CALIB = ROOT / "outputs/calibration.json"
MODEL = ROOT / "models/yolov8s.pt"
# when the local weights are missing, ultralytics downloads this one by name
MODEL_FALLBACK = "yolov8s.pt"

DEFAULT_FRAME_WIDTH = 1280


def direction_for_x(cx, frame_width=DEFAULT_FRAME_WIDTH):
    """demo mapping from an incident's horizontal position to a signal axis.

    the camera video and the sumo junction are unrelated, so this is arbitrary:
    the left half of the frame asks for NS green, the right half for EW green.
    """
    return "NS" if cx < frame_width / 2 else "EW"


def workers_enabled():
    return os.environ.get("TRAFFICSENSE_WORKERS", "1") != "0"


@asynccontextmanager
async def lifespan(app):
    if workers_enabled():
        Thread(target=_pipeline_thread, daemon=True).start()
        Thread(target=sumo.run_forever, daemon=True).start()
    yield
    sumo.stop()


app = FastAPI(title="TrafficSense API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# shared mutable state
state_lock = Lock()
current = None   # latest FrameState from the pipeline
frame_width = DEFAULT_FRAME_WIDTH
pipeline_error: str | None = None
events_log: list = []
event_subscribers: list[asyncio.Queue] = []

def _pipeline_thread():
    global pipeline_error
    try:
        _run_pipeline()
    except Exception as exc:
        # keep the reason so /summary can show it instead of "warming up" forever
        pipeline_error = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()


def _run_pipeline():
    global current, frame_width
    print(f"[pipeline] starting on {VIDEO.name}")
    for path, hint in ((VIDEO, "put a traffic video there"),
                       (CALIB, "run src/detection/calibrate.py first")):
        if not path.exists():
            raise FileNotFoundError(f"{path.relative_to(ROOT)} not found ({hint})")
    # imported here because it pulls in torch and ultralytics
    from pipeline_stream import PipelineStream

    model = MODEL if MODEL.exists() else MODEL_FALLBACK
    stream = PipelineStream(VIDEO, CALIB, model)
    frame_width = stream.width
    last_emit = time.time()
    target_dt = 1.0 / stream.fps_in
    last_frame_idx = -1
    for fs in stream.run(loop=True):
        # detect video loop restart -> clear stale events
        if fs.frame_idx < last_frame_idx:
            with state_lock:
                events_log.clear()
                for q in list(event_subscribers):
                    try:
                        q.put_nowait([{"_clear": True}])
                    except asyncio.QueueFull:
                        pass
        last_frame_idx = fs.frame_idx

        with state_lock:
            current = fs
            if fs.new_events:
                events_log.extend(fs.new_events)
                if len(events_log) > 200:
                    del events_log[:-200]
                # AUTO-PREEMPT: any HIGH incident triggers sumo signal preempt
                high_events = [e for e in fs.new_events if e.get("severity") == "HIGH"]
                if high_events:
                    e = high_events[0]
                    cx = e.get("position", [0, 0])[0]
                    direction = direction_for_x(cx, frame_width)
                    sumo.request_preempt(direction)
                    print(f"[AUTO-PREEMPT] {e['event_type']} severity={e['severity']} -> {direction}")
                # notify subscribers without blocking
                for q in list(event_subscribers):
                    try:
                        q.put_nowait(fs.new_events)
                    except asyncio.QueueFull:
                        pass
        # pace to roughly real-time playback (skip if cpu can't keep up)
        now = time.time()
        sleep = target_dt - (now - last_emit)
        if sleep > 0:
            time.sleep(sleep)
        last_emit = time.time()

sumo = SumoStream()

@app.get("/health")
def health():
    return {
        "status": "error" if pipeline_error else "ok",
        "workers_enabled": workers_enabled(),
        "pipeline_error": pipeline_error,
        "pipeline_running": current is not None,
        "signal_running": sumo.state["running"],
    }

@app.get("/signal/state")
def signal_state():
    return sumo.state

def _benchmark_pair(fixed_path: Path, adaptive_path: Path) -> dict | None:
    if not (fixed_path.exists() and adaptive_path.exists()):
        return None
    f = json.loads(fixed_path.read_text())["summary"]
    a = json.loads(adaptive_path.read_text())["summary"]
    return {
        "fixed": f,
        "adaptive": a,
        "wait_improvement_pct": round((f["avg_wait_time_sec"] - a["avg_wait_time_sec"]) / f["avg_wait_time_sec"] * 100, 1),
        "travel_improvement_pct": round((f["avg_travel_time_sec"] - a["avg_travel_time_sec"]) / f["avg_travel_time_sec"] * 100, 1),
        "clear_improvement_pct": round((f["duration_sec"] - a["duration_sec"]) / f["duration_sec"] * 100, 1),
    }

@app.get("/signal/comparison")
def signal_comparison():
    """returns synthetic + real benchmark results."""
    synthetic = _benchmark_pair(
        ROOT / "src/signals/fixed_log.json",
        ROOT / "src/signals/adaptive_log.json",
    )
    bengaluru = _benchmark_pair(
        ROOT / "src/signals/fixed_log_real.json",
        ROOT / "src/signals/adaptive_log_real.json",
    )
    out = {}
    if synthetic:
        out["synthetic"] = synthetic
        # back-compat: top-level fields point to synthetic
        out.update(synthetic)
    if bengaluru:
        out["bengaluru"] = bengaluru
    if not out:
        return JSONResponse({"status": "no_benchmark"}, status_code=503)
    return out

@app.post("/signal/preempt")
def signal_preempt(direction: str):
    """trigger emergency green for NS or EW direction."""
    direction = direction.upper()
    if direction not in ("NS", "EW"):
        return JSONResponse({"error": "direction must be NS or EW"}, status_code=400)
    sumo.request_preempt(direction)
    return {"requested": direction}

@app.post("/debug/fake_incident")
def fake_incident(direction: str = "NS"):
    """inject a fake HIGH incident for demo purposes."""
    fake = {
        "frame": current.frame_idx if current else 0,
        "time_sec": current.time_sec if current else 0.0,
        "track_id": -1,
        "vehicle_class": "demo",
        "event_type": "SUDDEN_BRAKE",
        "severity": "HIGH",
        "speed_kmh": 2.0,
        "median_speed_kmh": 30.0,
        "position": [frame_width * 0.25 if direction.upper() == "NS" else frame_width * 0.75, 400],
    }
    with state_lock:
        events_log.append(fake)
        for q in list(event_subscribers):
            try:
                q.put_nowait([fake])
            except asyncio.QueueFull:
                pass
    sumo.request_preempt(direction.upper())
    return {"injected": fake, "preempt": direction.upper()}

@app.get("/")
def root():
    return {"name": "TrafficSense", "endpoints": ["/health", "/summary", "/events", "/frame.jpg", "/stream.mjpg", "/ws/stream", "/signal/state", "/signal/comparison", "/signal/preempt", "/debug/fake_incident"]}

@app.get("/summary")
def summary():
    with state_lock:
        if current is None:
            if pipeline_error:
                return JSONResponse({"status": "error", "detail": pipeline_error}, status_code=503)
            return JSONResponse({"status": "warming_up"}, status_code=503)
        return {
            "frame_idx": current.frame_idx,
            "time_sec": round(current.time_sec, 2),
            "unique_vehicles": current.unique_vehicles,
            "counted_in": current.counted_in,
            "counted_out": current.counted_out,
            "median_speed_kmh": round(current.median_speed_kmh, 2),
            "count_by_class": current.count_by_class,
            "events_total": len(events_log),
        }

@app.get("/events")
def events(limit: int = 50):
    with state_lock:
        return events_log[-limit:]

@app.get("/frame.jpg")
def frame_jpg():
    with state_lock:
        if current is None or not current.jpeg_bytes:
            return Response(status_code=503)
        return Response(content=current.jpeg_bytes, media_type="image/jpeg")
    
@app.get("/stream.mjpg")
def stream_mjpg():
    """multipart mjpeg stream. one http connection, browser plays as video."""
    from fastapi.responses import StreamingResponse

    def gen():
        boundary = b"--frame"
        last_idx = -1
        while True:
            with state_lock:
                fs = current
            if fs is None or not fs.jpeg_bytes or fs.frame_idx == last_idx:
                time.sleep(0.02)
                continue
            last_idx = fs.frame_idx
            yield (
                boundary + b"\r\n"
                b"Content-Type: image/jpeg\r\n"
                b"Content-Length: " + str(len(fs.jpeg_bytes)).encode() + b"\r\n\r\n"
                + fs.jpeg_bytes + b"\r\n"
            )

    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame")

@app.websocket("/ws/stream")
async def ws_stream(ws: WebSocket):
    await ws.accept()
    q: asyncio.Queue = asyncio.Queue(maxsize=10)
    event_subscribers.append(q)
    try:
        # push periodic state updates + events as they happen
        while True:
            # send current summary every 200ms
            await asyncio.sleep(0.2)
            with state_lock:
                if current is None:
                    continue
                payload = {
                    "type": "summary",
                    "frame_idx": current.frame_idx,
                    "time_sec": round(current.time_sec, 2),
                    "unique_vehicles": current.unique_vehicles,
                    "counted_in": current.counted_in,
                    "counted_out": current.counted_out,
                    "median_speed_kmh": round(current.median_speed_kmh, 2),
                    "count_by_class": current.count_by_class,
                    "events_total": len(events_log),
                }
            await ws.send_text(json.dumps(payload))
            # drain any pending events
            while not q.empty():
                events = q.get_nowait()
                await ws.send_text(json.dumps({"type": "events", "events": events}))
    except WebSocketDisconnect:
        pass
    finally:
        if q in event_subscribers:
            event_subscribers.remove(q)