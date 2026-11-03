"""Provider text extraction keeps content order and rejects unsupported media."""

import pytest

from alphacore.execution.tools.web.text import page_text


@pytest.mark.parametrize("mime", ["text/plain", "text/markdown", "text/plain; charset=utf-8"])
def test_plain_text_is_preserved(mime):
    assert page_text("  first\nsecond\t ", mime) == "  first\nsecond\t "


def test_html_keeps_visible_order_and_decodes_entities():
    source = (
        "<h1>Heading &amp; text</h1><p> first <b>bold</b> end</p>"
        "<script>hidden<script>also hidden</script></script>"
        "<style>hidden</style><template>hidden</template><noscript>hidden</noscript>"
        "<ul><li>one</li><li>two</li></ul>"
    )
    assert page_text(source, "text/html") == "Heading & text\nfirst bold end\none\ntwo"
    assert page_text(source, "application/xhtml+xml; charset=utf-8") == page_text(
        source, "text/html"
    )


def test_unsupported_content_type_is_not_silently_treated_as_text():
    with pytest.raises(ValueError, match="unsupported_content_type"):
        page_text("payload", "application/zip")
