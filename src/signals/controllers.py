"""the adaptive signal rule, kept free of sumo so it can be tested on its own."""

MIN_GREEN = 10   # seconds a green must run before it may be cut short
MAX_GREEN = 50   # seconds after which the green always ends
HEAVIER_RATIO = 1.5  # the waiting axis needs this many times the queue of the green axis
MIN_WAITING_QUEUE = 3  # and at least this many halted vehicles


def should_switch(green_elapsed, my_queue, other_queue):
    """decide whether the current green should end.

    my_queue is the halted vehicles on the axis that has green, other_queue the
    halted vehicles on the axis that is waiting. returns the reason, or None to
    keep the green.
    """
    if green_elapsed >= MAX_GREEN:
        return "max_green"
    if (green_elapsed >= MIN_GREEN
            and other_queue > my_queue * HEAVIER_RATIO
            and other_queue >= MIN_WAITING_QUEUE):
        return "other_dir_heavier"
    return None
