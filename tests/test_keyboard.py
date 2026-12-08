import random

import pytest

from mac_computer_use_mcp.keyboard import char_delay, parse_keys


@pytest.mark.parametrize("spec,expected", [
    ("return", ([], "return")),
    ("Enter", ([], "return")),
    ("esc", ([], "escape")),
    ("backspace", ([], "delete")),
    ("cmd+space", (["cmd"], "space")),
    ("Command+C", (["cmd"], "c")),
    ("cmd + shift + 4", (["cmd", "shift"], "4")),
    ("alt+left", (["option"], "left")),
    ("ctrl+opt+cmd+delete", (["ctrl", "option", "cmd"], "delete")),
    ("cmd+cmd+v", (["cmd"], "v")),
    ("f5", ([], "f5")),
    ("cmd+=", (["cmd"], "=")),
    ("cmd+-", (["cmd"], "-")),
])
def test_parse_keys(spec, expected):
    assert parse_keys(spec) == expected


@pytest.mark.parametrize("spec", ["", "cmd+", "hyper+a", "cmd+notakey", "a+b"])
def test_parse_keys_rejects_bad_input(spec):
    with pytest.raises(ValueError):
        parse_keys(spec)


def test_typing_gaps():
    rng = random.Random(1)
    assert char_delay(0, rng) == 0.01
    gaps = [char_delay(1.0, rng) for _ in range(200)]
    assert all(0.02 <= g <= 0.09 for g in gaps)
    assert max(gaps) - min(gaps) > 0.04          # varies like a person
    assert all(g <= 0.09 * 0.33 for g in (char_delay(0.33, rng) for _ in range(50)))
