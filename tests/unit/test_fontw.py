"""Exact text widths and line breaks (visiowork/fontw.py): only for judging hand-drawn pages."""
import pytest

from visiowork import fontw, textw


def lines(text, room, size=12, font="Times New Roman"):
    return ["".join(c for c, _ in ln) for ln in fontw.wrap([(c, fontw.char_em(c, font) * size / 72) for c in text], room)]


@pytest.mark.parametrize("text,size,inches", [("39.0625MHz", 11, 0.811), ("*_parsed / *_final", 12, 1.203)])
def test_times_new_roman_is_as_wide_as_gdi_plus_measures_it(text, size, inches):
    assert fontw.width(text, size, "Times New Roman") == pytest.approx(inches, abs=0.001)
    assert textw.line_w(text, size) > inches * 1.2                 # the estimate the generated pages keep, for every font


@pytest.mark.parametrize("font,bold,inches", [("Arial", False, 0.556), ("Arial", True, 0.556), ("Calibri", False, 0.507), ("Calibri", True, 0.507),
                                              ("Times New Roman", False, 0.5), ("Courier New", False, 0.6)])
def test_a_digit_has_the_published_width_of_its_font(font, bold, inches):
    assert fontw.width("0", 72, font, bold) == pytest.approx(inches, abs=0.001)


def test_bold_is_wider_and_names_are_read_in_any_case():
    for f in ("Times New Roman", "Arial", "Calibri"):
        assert fontw.known(f.upper()) and fontw.width("pulse_a", 10, f, True) > fontw.width("pulse_a", 10, f)


def test_an_unknown_font_is_as_wide_as_arial_and_at_least_085_of_it():
    for bold in (False, True):
        plain = fontw.width("pulse_a", 10, "Arial", bold)
        assert not fontw.known("Some Font") and fontw.width("pulse_a", 10, "Some Font", bold) == pytest.approx(plain)
        assert fontw.width("pulse_a", 10, "Some Font", bold, low=True) == pytest.approx(0.85 * plain)
    assert fontw.width("pulse_a", 10, "Arial", low=True) == fontw.width("pulse_a", 10, "Arial")


@pytest.mark.parametrize("font,cjk", [("Some Mono", 1.0), ("Some Code Pro", 1.0), ("Consolas", 1.0), ("Some Mono CN", 1.2), ("Some Code TC Light", 1.2),
                                      ("Some Mono JPX", 1.0)])
def test_a_monospaced_font_by_its_name(font, cjk):
    for low in (False, True):
        assert fontw.width("il_W", 72, font, low=low) == pytest.approx(2.4)
        assert fontw.width("資料", 72, font, low=low) == pytest.approx(2 * cjk)


def test_a_cjk_character_is_one_em():
    for f in ("Times New Roman", "Arial", "Some Font", "Some Font TC"):
        assert fontw.width("資料", 72, f) == fontw.width("資料", 72, f, low=True) == 2.0


def test_words_wrap_at_the_width_of_the_block():
    assert lines("*_parsed / *_final", 1.3) == ["*_parsed / *_final"]
    assert lines("*_parsed / *_final", 0.9) == ["*_parsed /", "*_final"]
    assert lines("one\ntwo three", None) == ["one", "two three"]
    assert lines("tick-out", 0.4) == ["tick-", "out"]
    assert lines("資料資料", 0.34) == ["資料", "資料"]


def test_a_word_wider_than_the_block_is_broken_inside():
    got = lines("aaaaaaaaaa", 0.3)
    assert len(got) > 1 and "".join(got) == "a" * 10
    assert lines("abc", 0.0) == ["a", "b", "c"]                    # no room at all: a character a line, never an endless loop
