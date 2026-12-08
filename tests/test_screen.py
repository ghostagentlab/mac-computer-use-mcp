import pytest

from mac_computer_use_mcp.screen import MAX_LONG_EDGE, MAX_PIXELS, ScreenMap, fit_size, plan_zoom

SCREENS = [(1512, 982), (1728, 1117), (1440, 900), (1280, 800), (2560, 1440),
           (3360, 1890), (1920, 1080), (800, 600), (6016, 3384)]


@pytest.mark.parametrize("w,h", SCREENS)
def test_fit_size_within_limits_and_keeps_aspect(w, h):
    iw, ih = fit_size(w, h)
    assert iw * ih <= MAX_PIXELS
    assert max(iw, ih) <= MAX_LONG_EDGE
    assert iw <= w and ih <= h
    assert abs(iw / ih - w / h) < 0.01


def test_fit_size_never_scales_up():
    assert fit_size(800, 600) == (800, 600)


def test_fit_size_rejects_bad_size():
    with pytest.raises(ValueError):
        fit_size(0, 100)


@pytest.mark.parametrize("w,h", SCREENS)
def test_corners_and_centre_map_inside_screen(w, h):
    m = ScreenMap.for_screen(w, h)
    # An image pixel covers a block of screen points; we aim at its centre.
    ox, oy = m.to_screen(0, 0)
    assert 0 <= ox <= w / m.image_w and 0 <= oy <= h / m.image_h
    sx, sy = m.to_screen(m.image_w - 1, m.image_h - 1)
    assert w - 1 - w / m.image_w <= sx <= w - 1
    assert h - 1 - h / m.image_h <= sy <= h - 1
    cx, cy = m.to_screen(m.image_w / 2, m.image_h / 2)
    assert abs(cx - w / 2) <= w / m.image_w and abs(cy - h / 2) <= h / m.image_h


@pytest.mark.parametrize("w,h", SCREENS)
def test_round_trip_error_is_under_one_image_pixel(w, h):
    m = ScreenMap.for_screen(w, h)
    scale_x, scale_y = w / m.image_w, h / m.image_h
    for x in range(0, w, 37):
        for y in range(0, h, 41):
            ix, iy = m.to_image(x, y)
            sx, sy = m.to_screen(ix, iy)
            assert abs(sx - x) <= scale_x + 1
            assert abs(sy - y) <= scale_y + 1


def test_no_scaling_is_identity():
    m = ScreenMap.for_screen(800, 600)
    for x, y in [(0, 0), (123, 456), (799, 599)]:
        assert m.to_screen(x, y) == (x, y)
        assert m.to_image(x, y) == (x, y)


@pytest.mark.parametrize("x,y", [(-1, 10), (10, -1), (10_000, 10), (10, 10_000)])
def test_off_image_coordinates_are_rejected(x, y):
    m = ScreenMap.for_screen(1512, 982)
    with pytest.raises(ValueError, match="outside the screenshot"):
        m.to_screen(x, y)


def test_rejects_exact_image_edge():
    m = ScreenMap.for_screen(1512, 982)
    with pytest.raises(ValueError):
        m.to_screen(m.image_w, 0)


def test_zoom_crops_matching_raw_region():
    m = ScreenMap.for_screen(1352, 878)       # scaled Retina screen
    z = plan_zoom(m, 2704, 1756, 100, 50, 300, 150)
    kx = 2704 / m.image_w
    assert z.crop == (round(100 * kx), round(50 * kx), round(300 * kx), round(150 * kx))
    assert z.out_w >= z.crop[2] - z.crop[0]   # at least native sharpness
    assert z.out_w * z.out_h <= MAX_PIXELS


def test_zoom_enlarges_small_regions():
    m = ScreenMap.for_screen(1512, 982)
    z = plan_zoom(m, 3024, 1964, 10, 10, 40, 30)
    assert max(z.out_w, z.out_h) >= 800
    assert z.scale > 20


def test_zoom_on_whole_screen_stays_within_limits():
    m = ScreenMap.for_screen(1512, 982)
    z = plan_zoom(m, 3024, 1964, 0, 0, m.image_w, m.image_h)
    assert z.out_w * z.out_h <= MAX_PIXELS and max(z.out_w, z.out_h) <= MAX_LONG_EDGE


def test_zoom_clamps_and_orders_region():
    m = ScreenMap.for_screen(1512, 982)
    z = plan_zoom(m, 3024, 1964, 500, 400, -20, -30)
    assert (z.left, z.top, z.right, z.bottom) == (0, 0, 500, 400)


def test_zoom_rejects_tiny_region():
    m = ScreenMap.for_screen(1512, 982)
    with pytest.raises(ValueError):
        plan_zoom(m, 3024, 1964, 10, 10, 12, 12)


def test_zoom_point_maps_back_to_the_same_screen_spot():
    m = ScreenMap.for_screen(1352, 878)
    z = plan_zoom(m, 2704, 1756, 100, 50, 300, 150)
    # The centre of the zoom image is the centre of the region.
    sx, sy = z.to_screen(z.out_w / 2, z.out_h / 2)
    cx, cy = m.to_screen(200, 100)
    assert abs(sx - cx) <= 1 and abs(sy - cy) <= 1
    # Zoom clicks are finer than screenshot pixels.
    a = z.to_screen(10, 10)
    b = z.to_screen(14, 10)
    assert b[0] - a[0] <= 2


def test_zoom_point_outside_is_rejected():
    m = ScreenMap.for_screen(1352, 878)
    z = plan_zoom(m, 2704, 1756, 100, 50, 300, 150)
    with pytest.raises(ValueError, match="outside the zoomed image"):
        z.to_screen(z.out_w, 5)
