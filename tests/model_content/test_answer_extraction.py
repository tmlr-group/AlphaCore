import pytest

from alphacore.text import (
    ANSWER_STATEMENT_RE,
    after_thinking,
    answer_block,
    json_tail_answer,
    normalize_latex,
    scan_boxed,
    strip_presentation,
    tail,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (r"First \boxed{7}, then \boxed{\frac{408}{2}}", r"\frac{408}{2}"),
        (r"First \boxed{7}, then \boxed{unfinished", None),
        (None, None),
    ],
)
def test_box_scanning_preserves_balancing_and_last_marker(text, expected):
    assert scan_boxed(text) == expected


def test_segment_scanning_does_not_choose_a_scoring_protocol():
    text = "<think>candidate</think>first<think>second</think><answer>7</answer><answer>42</answer>"
    visible = after_thinking(text)
    assert visible == "<answer>7</answer><answer>42</answer>"
    assert answer_block(visible) == "42"
    assert after_thinking("<think>unfinished") == "<think>unfinished"
    assert answer_block("<answer>unfinished") is None
    assert tail("12345", 3) == "345"
    assert tail("12345", 0) == ""


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('```json\n{"reasoning":"try 12", "final_answer":277}\n```', "277"),
        ('{"answer":"204"}', "204"),
        ('{"answer":true}', None),
        ('{"answer":[204]}', None),
        ('{"answer":{"value":204}}', None),
        ('{"answer":204} trailing prose', None),
        ('{"answer":204,}', None),
    ],
)
def test_json_marker_preserves_strict_scalar_tail(text, expected):
    assert json_tail_answer(text) == expected


def test_wrappers_preserve_units_percent_and_numeric_spelling():
    assert strip_presentation("**204.**") == "204"
    assert normalize_latex(r"\text{$0204$}") == "0204"
    assert normalize_latex("204 cm") == "204 cm"
    assert normalize_latex("50%") == "50%"
    assert normalize_latex(r"\frac{408}{2}") == r"\frac{408}{2}"
    assert ANSWER_STATEMENT_RE.search("The final answer is 204").group(1) == "204"
    assert ANSWER_STATEMENT_RE.search("\u6700\u7ec8\u7b54\u6848\u662f204").group(2) == "204"
