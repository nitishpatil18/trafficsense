from controllers import HEAVIER_RATIO, MAX_GREEN, MIN_GREEN, MIN_WAITING_QUEUE, should_switch


def test_keeps_green_when_nothing_waits():
    assert should_switch(MIN_GREEN + 5, 4, 0) is None


def test_max_green_always_ends_the_green():
    assert should_switch(MAX_GREEN, 0, 0) == "max_green"
    assert should_switch(MAX_GREEN + 7, 30, 0) == "max_green"


def test_never_switches_before_min_green():
    # the other axis is far heavier, but the green is too young
    assert should_switch(MIN_GREEN - 1, 0, 50) is None


def test_switches_when_other_axis_is_clearly_heavier():
    assert should_switch(MIN_GREEN, 2, 10) == "other_dir_heavier"


def test_needs_the_ratio_not_just_more_vehicles():
    my = 10
    other_equal_ratio = my * HEAVIER_RATIO       # not strictly greater than my * ratio
    assert should_switch(MIN_GREEN, my, other_equal_ratio) is None
    assert should_switch(MIN_GREEN, my, other_equal_ratio + 1) == "other_dir_heavier"


def test_needs_a_minimum_waiting_queue():
    # 2 waiting vs 0 is a big ratio but too few cars to bother
    assert MIN_WAITING_QUEUE == 3
    assert should_switch(MIN_GREEN, 0, 2) is None
    assert should_switch(MIN_GREEN, 0, 3) == "other_dir_heavier"
