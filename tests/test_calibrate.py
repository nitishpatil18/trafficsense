import pytest

from calibrate import build_calibration


def test_meters_per_pixel():
    out = build_calibration("v.mp4", [(0, 0), (30, 40)], 3.5, [(1, 1), (9, 9)])
    assert out["pixel_distance"] == 50.0
    assert out["meters_per_pixel"] == pytest.approx(0.07)
    assert out["counting_line"] == [[1, 1], [9, 9]]
    assert out["video"] == "v.mp4"


@pytest.mark.parametrize("calib,meters,line", [
    ([(0, 0)], 3.5, [(1, 1), (2, 2)]),                # one calibration point
    ([(0, 0), (3, 4)], 3.5, [(1, 1)]),                # one line point
    ([(5, 5), (5, 5)], 3.5, [(1, 1), (2, 2)]),        # same pixel twice
    ([(0, 0), (3, 4)], 0, [(1, 1), (2, 2)]),          # zero distance
    ([(0, 0), (3, 4)], -2.0, [(1, 1), (2, 2)]),       # negative distance
])
def test_rejects_bad_input(calib, meters, line):
    with pytest.raises(ValueError):
        build_calibration("v.mp4", calib, meters, line)
