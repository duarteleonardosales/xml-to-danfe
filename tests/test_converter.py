"""Testes unitários básicos para o conversor e pré-visualização."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
import unittest

from core.converter import (
    ConversionError,
    RenderOptions,
    convert_xml_bytes,
    format_access_key,
    format_brl,
)
from core.preview import build_zip_bytes, count_pdf_pages, render_pdf_page_png

SAMPLE_XML = Path(__file__).resolve().parent.parent / "samples" / "exemplo_nfe.xml"


class TestConverter(unittest.TestCase):
    def setUp(self) -> None:
        self.xml_bytes = SAMPLE_XML.read_bytes()

    def test_convert_nfe_standard_auto(self) -> None:
        result = convert_xml_bytes("exemplo_nfe.xml", self.xml_bytes)
        self.assertTrue(result.pdf_bytes.startswith(b"%PDF"))
        self.assertEqual(result.metadata.doc_type, "nfe")
        self.assertEqual(result.metadata.number, "1234")
        self.assertEqual(result.metadata.series, "1")
        self.assertEqual(result.metadata.total_value, 12000.0)
        self.assertEqual(result.metadata.layout_used, "NT 2026.010")
        self.assertEqual(count_pdf_pages(result.pdf_bytes), 1)

        png = render_pdf_page_png(result.pdf_bytes, page_index=0, scale=1.5)
        self.assertTrue(png.startswith(b"\x89PNG"))

    def test_convert_nfe_moc_7_0_and_label(self) -> None:
        moc_opts = RenderOptions(danfe_layout="moc_7_0", receipt_pos="bottom", watermark_cancelled=True)
        moc_res = convert_xml_bytes("nota.xml", self.xml_bytes, options=moc_opts)
        self.assertTrue(moc_res.pdf_bytes.startswith(b"%PDF"))
        self.assertEqual(moc_res.metadata.layout_used, "MOC 7.0")

        label_opts = RenderOptions(danfe_mode="label", label_width=100, label_height=150, label_display_items=True)
        label_res = convert_xml_bytes("nota.xml", self.xml_bytes, options=label_opts)
        self.assertTrue(label_res.pdf_bytes.startswith(b"%PDF"))
        self.assertIn("Etiqueta", label_res.metadata.layout_used)

    def test_convert_latin1_encoding(self) -> None:
        latin_bytes = self.xml_bytes.decode("utf-8").replace('encoding="UTF-8"', 'encoding="ISO-8859-1"').encode("latin-1")
        res = convert_xml_bytes("latin.xml", latin_bytes)
        self.assertTrue(res.pdf_bytes.startswith(b"%PDF"))

    def test_invalid_xml_raises_friendly_error(self) -> None:
        with self.assertRaises(ConversionError):
            convert_xml_bytes("bad.xml", b"<nfe><broken>")
        with self.assertRaises(ConversionError):
            convert_xml_bytes("empty.xml", b"   ")
        with self.assertRaises(ConversionError):
            convert_xml_bytes("unknown.xml", b"<root><foo>bar</foo></root>")

    def test_helpers_and_zip(self) -> None:
        self.assertEqual(format_brl(1234.5), "R$ 1.234,50")
        self.assertEqual(format_access_key("12345678"), "1234 5678")

        zip_bytes = build_zip_bytes([("a.pdf", b"1"), ("a.pdf", b"2")])
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            names = sorted(zf.namelist())
        self.assertEqual(names, ["a.pdf", "a_1.pdf"])


if __name__ == "__main__":
    unittest.main()
