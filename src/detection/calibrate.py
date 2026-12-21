"""
interactive calibration: click two points on a frame and enter the real-world
distance between them in meters, then click two points for the counting line.
saves meters_per_pixel and the counting line.

    python src/detection/calibrate.py
    python src/detection/calibrate.py --video data/videos/incident_sample.mp4 \\
        --out outputs/calibration_incident.json

the defaults match what server.py reads (traffic_sample.mp4 and outputs/calibration.json).
"""
import argparse
import json
from pathlib import Path

DEFAULT_VIDEO = Path("data/videos/traffic_sample.mp4")
DEFAULT_OUT = Path("outputs/calibration.json")


def build_calibration(video, calib_points, real_meters, line_points):
    """turn two clicked points and their real distance into the calibration dict."""
    if len(calib_points) != 2 or len(line_points) != 2:
        raise ValueError("need exactly 2 calibration points and 2 counting line points")
    if real_meters <= 0:
        raise ValueError("real-world distance must be positive")
    (x1, y1), (x2, y2) = calib_points
    pix_dist = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    if pix_dist == 0:
        raise ValueError("the two calibration points are the same pixel")
    return {
        "video": str(video),
        "calib_points": [list(p) for p in calib_points],
        "calib_real_meters": real_meters,
        "pixel_distance": pix_dist,
        "meters_per_pixel": real_meters / pix_dist,
        "counting_line": [list(p) for p in line_points],
    }


def main():
    import cv2   # imported here so build_calibration can be used and tested without opencv

    ap = argparse.ArgumentParser(description="calibrate pixel scale and counting line")
    ap.add_argument("--video", type=Path, default=DEFAULT_VIDEO)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--frame", type=int, default=100, help="frame to click on (default 100, steadier than 0)")
    args = ap.parse_args()

    clicks, line_pts = [], []
    mode = ["calib"]   # "calib" -> "line" -> "done"

    def on_mouse(event, x, y, flags, param):
        if event != cv2.EVENT_LBUTTONDOWN:
            return
        if mode[0] == "calib" and len(clicks) < 2:
            clicks.append((x, y))
            if len(clicks) == 2:
                mode[0] = "line"
                print("now click 2 points to define the counting line (a virtual line "
                      "vehicles must cross to be counted).")
        elif mode[0] == "line" and len(line_pts) < 2:
            line_pts.append((x, y))
            if len(line_pts) == 2:
                mode[0] = "done"

    cap = cv2.VideoCapture(str(args.video))
    cap.set(cv2.CAP_PROP_POS_FRAMES, args.frame)
    ok, frame = cap.read()
    cap.release()
    if not ok:
        raise SystemExit(f"could not read frame {args.frame} of {args.video}")

    cv2.namedWindow("calibrate")
    cv2.setMouseCallback("calibrate", on_mouse)
    print("step 1: click 2 points on the road whose real-world distance you know.")
    print("        good choice: across a lane (~3.5m), or along a lane marker (~3m dash).")
    print("        press 'r' to reset, 'q' to quit.")

    while True:
        disp = frame.copy()
        for i, p in enumerate(clicks):
            cv2.circle(disp, p, 6, (0, 0, 255), -1)
            cv2.putText(disp, f"c{i+1}", (p[0] + 8, p[1] - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
        if len(clicks) == 2:
            cv2.line(disp, clicks[0], clicks[1], (0, 0, 255), 2)
        for i, p in enumerate(line_pts):
            cv2.circle(disp, p, 6, (0, 255, 255), -1)
            cv2.putText(disp, f"L{i+1}", (p[0] + 8, p[1] - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
        if len(line_pts) == 2:
            cv2.line(disp, line_pts[0], line_pts[1], (0, 255, 255), 2)
        cv2.putText(disp, f"mode: {mode[0]}", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        cv2.imshow("calibrate", disp)
        key = cv2.waitKey(20) & 0xff
        if key == ord("q"):
            cv2.destroyAllWindows()
            return
        if key == ord("r"):
            clicks.clear()
            line_pts.clear()
            mode[0] = "calib"
        if mode[0] == "done":
            cv2.waitKey(500)
            break
    cv2.destroyAllWindows()

    (x1, y1), (x2, y2) = clicks
    pix_dist = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    real_m = float(input(f"\nyou clicked 2 points {pix_dist:.1f} px apart.\n"
                         f"enter real-world distance between them in meters "
                         f"(e.g. 3.5 for a lane width): "))
    out = build_calibration(args.video, clicks, real_m, line_pts)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=2))
    print(f"\nmeters_per_pixel = {out['meters_per_pixel']:.5f}")
    print(f"saved: {args.out}")


if __name__ == "__main__":
    main()
