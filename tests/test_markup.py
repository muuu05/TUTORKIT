import pytest

from tutorkit import markup


def test_plain_and_tags():
    s = "Our language [[1|helps to reveal]] our <<deeper>> assumptions."
    assert markup.plain(s) == "Our language helps to reveal our deeper assumptions."
    assert markup.tags_in(s) == [(1, "helps to reveal")]


def test_nesting_fix_contains_tag():
    s = "<<But after [[5|this brief moment of rest]], the pendulum swings back.>>"
    assert markup.tags_in(s) == [(5, "this brief moment of rest")]
    sp = markup.spans(s)
    assert sp.text == "But after this brief moment of rest, the pendulum swings back."
    a, b = sp.tags[5]
    assert sp.text[a:b] == "this brief moment of rest"
    assert sp.fixes == [(0, len(sp.text))]


def test_nesting_tag_contains_fix():
    s = "keep [[2|<<what>> matters]] close"
    sp = markup.spans(s)
    assert sp.text == "keep what matters close"
    assert sp.text[slice(*sp.tags[2])] == "what matters"
    assert sp.text[slice(*sp.fixes[0])] == "what"


def test_form_and_backticks():
    nodes = markup.parse("helps [ {to reveal} / revealing ] — `doubt the belief`")
    kinds = [n.kind for n in nodes]
    assert markup.OK in kinds and markup.EN in kinds


@pytest.mark.parametrize("bad", ["open [[1|never closed", "stray ]] here", "[[x|no number]]", "<<open", "a } b"])
def test_errors(bad):
    with pytest.raises(markup.MarkupError):
        markup.parse(bad)


def test_html_detection_ignores_fix_markup():
    assert markup.html_tags("<<simultaneously>> and <<do>>") == []
    assert markup.html_tags("x <span class='en'>y</span>") == ["<span class='en'>", "</span>"]


def test_upgrade_legacy_html():
    s, n = markup.upgrade_legacy_html("밑줄 친 <i>a</i> = ③ <span class='en'>b c</span>, <span class='ko'>가</span>")
    assert s == "밑줄 친 `a` = ③ `b c`, 가"
    assert n == 3
