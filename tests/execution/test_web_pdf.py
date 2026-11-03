"""Bounded document worker provider parity."""

import io

import pytest

from alphacore.execution.tools.web._pdf import extract

pypdf = pytest.importorskip("pypdf")


def document(text=True, encrypted=False):
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    if text:
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject(
                    {
                        NameObject("/F1"): writer._add_object(font),
                    }
                )
            }
        )
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 10 100 Td (Evidence number 42.) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
    if encrypted:
        writer.encrypt("fixture-password")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize(
    "data,code",
    [
        (b"not a PDF", "invalid_pdf"),
        (document(text=False), "pdf_no_text"),
        (document(encrypted=True), "pdf_encrypted"),
    ],
)
def test_pdf_failure_codes(data, code):
    assert extract(data) == {"error": code}
