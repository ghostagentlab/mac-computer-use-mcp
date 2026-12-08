import random

import pytest

from mac_computer_use_mcp.mouse import _BUTTONS, MOTION, plan_path, scatter, scroll_amounts

W, H = 1512, 982


@pytest.mark.parametrize("motion", list(MOTION))
@pytest.mark.parametrize("seed", range(20))
def test_path_ends_exactly_on_target(motion, seed):
    rng = random.Random(seed)
    start = (rng.randint(0, W - 1), rng.randint(0, H - 1))
    end = (rng.randint(0, W - 1), rng.randint(0, H - 1))
    path = plan_path(start, end, W, H, motion, rng=rng)
    assert path[-1] == end


@pytest.mark.parametrize("seed", range(50))
def test_in_between_points_never_touch_corners_or_leave_screen(seed):
    rng = random.Random(seed)
    # Start and end near corners so the curve is most likely to overshoot.
    start = rng.choice([(5, 5), (W - 6, 5), (5, H - 6), (W - 6, H - 6)])
    end = rng.choice([(5, 5), (W - 6, 5), (5, H - 6), (W - 6, H - 6)])
    path = plan_path(start, end, W, H, "slow", rng=rng)
    for x, y in path[:-1]:
        assert 3 <= x <= W - 4 and 3 <= y <= H - 4


def test_instant_is_a_single_jump():
    assert plan_path((0, 0), (500, 400), W, H, "instant") == [(500, 400)]


def test_tiny_move_is_a_single_jump():
    assert plan_path((100, 100), (101, 100), W, H, "natural") == [(101, 100)]


def test_slow_has_more_steps_than_natural():
    rng = random.Random(1)
    natural = plan_path((100, 100), (900, 700), W, H, "natural", rng=rng)
    slow = plan_path((100, 100), (900, 700), W, H, "slow", rng=rng)
    assert len(slow) > len(natural) > 8


def test_path_has_no_big_jumps():
    rng = random.Random(3)
    path = plan_path((50, 50), (1400, 900), W, H, "natural", rng=rng)
    prev = (50, 50)
    for p in path:
        assert abs(p[0] - prev[0]) + abs(p[1] - prev[1]) < 120
        prev = p


@pytest.mark.parametrize("direction,expected", [
    ("up", (5, 0)), ("down", (-5, 0)), ("left", (0, 5)), ("right", (0, -5))])
def test_scroll_amounts(direction, expected):
    assert scroll_amounts(direction, 5) == expected


def test_scroll_amount_must_be_positive():
    with pytest.raises(ValueError):
        scroll_amounts("up", 0)


@pytest.mark.parametrize("seed", range(200))
def test_scatter_stays_close_and_on_screen(seed):
    rng = random.Random(seed)
    x, y = scatter(5, 970, 5, W, H, rng)
    assert abs(x - 5) <= 12 and abs(y - 970) <= 12
    assert 0 <= x < W and 0 <= y < H


def test_scatter_zero_is_exact():
    assert scatter(300, 400, 0, W, H) == (300, 400)


def test_scatter_varies():
    rng = random.Random(7)
    points = {scatter(500, 500, 5, W, H, rng) for _ in range(50)}
    assert len(points) > 10


def test_all_buttons_have_events():
    assert set(_BUTTONS) == {"left", "right", "middle"}
