"""
Checks on the shared chart look (_look/look.py): the colours can be told apart by colour-blind readers,
the text can be read on its background, and a chart comes out once for a light page and once for a dark one.

These need matplotlib, which the GitHub run does not install, so they run on a computer that has it.
"""

import itertools

import numpy as np
import pytest

pytest.importorskip("matplotlib")

from conftest import ROOT, load

look = load("_look", "look")
LOOKS = [look.LIGHT, look.DARK]

# How red-blind, green-blind and blue-blind eyes see colour (Machado, Oliveira and Fernandes, 2009, full severity).
COLOUR_BLIND = {
    "red-blind": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
    "green-blind": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
    "blue-blind": [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]],
}


def linear(colour):
    """'#rrggbb' as three numbers proportional to light, which is what the sums below need."""
    c = np.array([int(colour[i : i + 2], 16) for i in (1, 3, 5)]) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def oklab(rgb):
    """A colour space in which equal distances look like equal differences (Ottosson, 2020)."""
    lms = np.cbrt(np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566],
                            [0.0883024619, 0.2817188376, 0.6299787005]]) @ rgb)
    return np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
                     [0.0259040371, 0.7827717662, -0.8086757660]]) @ lms


def difference(a, b, eye=None):
    """How different two colours look, on a scale where 2 is just noticeable and 100 is black against white."""
    a, b = linear(a), linear(b)
    if eye:
        a, b = (np.clip(np.array(COLOUR_BLIND[eye]) @ c, 0, 1) for c in (a, b))
    return 100 * np.linalg.norm(oklab(a) - oklab(b))


def contrast(a, b):
    """The WCAG contrast ratio: 1 is no contrast, 21 is black on white."""
    light = sorted((linear(c) @ np.array([0.2126, 0.7152, 0.0722]) for c in (a, b)), reverse=True)
    return (light[0] + 0.05) / (light[1] + 0.05)


@pytest.mark.parametrize("t", LOOKS, ids=lambda t: t.name)
def test_series_colours_differ_for_every_kind_of_colour_vision(t):
    assert len(t.series) == 3  # the look allows three series and no more
    for a, b in itertools.combinations(t.series, 2):
        assert difference(a, b) >= 15
        for eye in COLOUR_BLIND:
            assert difference(a, b, eye) >= 8, f"{a} and {b} look alike to {eye} eyes"


@pytest.mark.parametrize("t", LOOKS, ids=lambda t: t.name)
def test_the_accent_stands_apart_from_the_greys_it_sits_beside(t):
    for grey in (t.ink, t.mid, t.pale):
        for eye in [None, *COLOUR_BLIND]:
            assert difference(t.accent, grey, eye) >= 8


@pytest.mark.parametrize("t", LOOKS, ids=lambda t: t.name)
def test_text_and_marks_can_be_read_on_the_background(t):
    assert contrast(t.ink, t.surface) >= 7  # main text
    assert contrast(t.quiet, t.surface) >= 4.5  # small grey text
    assert contrast(t.on_ink, t.ink) >= 7 and contrast(t.on_pale, t.pale) >= 7  # figures written on bars
    for mark in [t.accent, t.mid, *t.series]:
        assert contrast(mark, t.surface) >= 2.5  # bars, lines and dots


def test_a_chart_is_saved_once_for_a_light_page_and_once_for_a_dark_one(tmp_path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.image
    import matplotlib.pyplot as plt

    for t in look.modes():
        fig = plt.figure(figsize=(6, 4))
        top = look.header(fig, "00  A test", "42", ["a number", "and what it means"], ["a fact"], t)
        ax = fig.add_axes([0.1, 0.1, 0.8, max(top - 0.1, 0.05)])
        ax.bar([0, 1], [1, 2], color=[t.ink, t.accent])
        look.figures(ax)
        look.title(ax, "Fig 1  A test", "Two bars,\none of them orange", t, key=[(t.accent, "the finding")])
        look.footer(fig, "Source: nowhere.", t)
        look.save(fig, tmp_path / "result", t, dpi=40)

    corners = {name: matplotlib.image.imread(tmp_path / name)[0, 0, :3] for name in ("result.png", "result_dark.png")}
    assert corners["result.png"].min() > 0.95  # a white page
    assert corners["result_dark.png"].max() < 0.15  # a dark one


def test_cover_numbers_are_in_the_readme():
    """The front page's cover picture states one number for each project. Each must still be stated in the README."""
    cover = load("_look", "cover")
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    missing = [name for _, name, _, _, proof in cover.PROJECTS if proof not in readme]
    assert not missing, missing
    assert sum(first for _, _, _, first, _ in cover.PROJECTS) == 7  # "Start with these seven"
