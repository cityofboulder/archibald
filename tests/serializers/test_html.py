"""Tests for strip_html."""

import pytest

from archibald.serializers._html import strip_html


class TestStripHtml:
    @pytest.mark.parametrize(
        "html,expected",
        [
            ("The coverage area.", "The coverage area."),
            ("a\n   b", "a b"),
            ('<div><span style="color:red">a</span> b</div>', "a b"),
            ("<DIV><P>a</P><P>b</P></DIV>", "a\n\nb"),
            ("a<br />b", "a\nb"),
            ("a<br>b", "a\nb"),
            ("&quot;a&quot; &amp; b", '"a" & b'),
            ("a&nbsp;&nbsp; b", "a b"),
            ('see <a href="https://example.com">here</a>.', "see here."),
            ("a<script>alert(1)</script><style>p {}</style>b", "ab"),
            ("<p>a</p><div></div><p><span /></p><p>b</p>", "a\n\nb"),
            ("  <p>  a  </p>  ", "a"),
        ],
        ids=[
            "plain_text",
            "source_newline",
            "nested_div_span",
            "uppercase_tags",
            "self_closing_br",
            "open_br",
            "entities",
            "nbsp_runs",
            "link_keeps_text",
            "script_and_style_dropped",
            "blank_lines_collapsed",
            "ends_trimmed",
        ],
    )
    def test_returns_plain_text_when_given_html(self, html, expected):
        result = strip_html(html)

        assert result == expected

    @pytest.mark.parametrize(
        "html",
        [None, "   ", "<div><span /></div>", "&nbsp;"],
        ids=["none", "whitespace", "empty_tags", "nbsp_only"],
    )
    def test_returns_none_when_no_text_is_left(self, html):
        result = strip_html(html)

        assert result is None
