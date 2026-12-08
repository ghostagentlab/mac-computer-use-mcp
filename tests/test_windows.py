from mac_computer_use_mcp.windows import fit_on_main, pull_into_window

WIN = (100, 100, 600, 400)  # x, y, w, h


def test_point_inside_window_is_unchanged():
    assert pull_into_window(300, 300, WIN) == (300, 300)


def test_point_in_shadow_band_is_pulled_inside():
    assert pull_into_window(90, 300, WIN) == (122, 300)     # left shadow
    assert pull_into_window(300, 95, WIN) == (300, 122)     # top shadow
    assert pull_into_window(710, 510, WIN) == (690, 490)    # bottom-right shadow


def test_point_far_away_is_unchanged():
    assert pull_into_window(20, 10, WIN) == (20, 10)        # menu bar
    assert pull_into_window(300, 300, None) == (300, 300)


def test_window_on_main_display_is_left_alone():
    assert fit_on_main((100, 50, 800, 600), 1512, 982) is None


def test_window_on_other_display_is_brought_over_and_shrunk():
    x, y, w, h = fit_on_main((1600, 100, 2000, 1200), 1512, 982)
    assert (w, h) == (1512, 982 - 25)
    assert x == 0 and y == 25


def test_small_window_is_centred():
    x, y, w, h = fit_on_main((-900, 200, 600, 400), 1512, 982)
    assert (w, h) == (600, 400) and x == (1512 - 600) // 2
