import pytest

from mac_computer_use_mcp import control
from mac_computer_use_mcp.indicator import choose_side, hits

FRAMES = {"left": (10, 39, 290, 34), "right": (1052, 39, 290, 34)}


def test_hits_inside_and_near():
    assert hits(FRAMES["right"], 1100, 50)
    assert hits(FRAMES["right"], 1040, 50)        # just outside, within the pad
    assert not hits(FRAMES["right"], 600, 400)


def test_badge_stays_when_not_in_the_way():
    assert choose_side(FRAMES, [(600, 400)], "right") == "right"
    assert choose_side(FRAMES, [], "left") == "left"


def test_badge_moves_off_a_click_target():
    assert choose_side(FRAMES, [(1200, 55)], "right") == "left"
    assert choose_side(FRAMES, [(100, 55)], "left") == "right"


def test_badge_stays_put_when_both_sides_are_in_the_way():
    assert choose_side(FRAMES, [(100, 55), (1200, 55)], "right") == "right"


def test_stop_switch():
    control.STOPPED.clear()
    control.check()  # no error
    control.STOPPED.set()
    try:
        with pytest.raises(control.Stopped):
            control.check()
    finally:
        control.STOPPED.clear()
