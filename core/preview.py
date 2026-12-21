"""Renderização de páginas PDF em imagens PNG para pré-visualização e geração de ZIP."""

from __future__ import annotations

import io
import zipfile
from typing import Iterable

import pypdfium2 as pdfium


def count_pdf_pages(pdf_bytes: bytes) -> int:
    """Retorna a quantidade de páginas do PDF."""
    doc = pdfium.PdfDocument(pdf_bytes)
    try:
        return len(doc)
    finally:
        doc.close()


def render_pdf_page_png(pdf_bytes: bytes, page_index: int = 0, scale: float = 2.0) -> bytes:
    """Renderiza uma página específica do PDF como PNG nítido em memória."""
    doc = pdfium.PdfDocument(pdf_bytes)
    try:
        safe_index = max(0, min(page_index, len(doc) - 1))
        page = doc[safe_index]
        try:
            bitmap = page.render(scale=scale)
            pil_image = bitmap.to_pil()
            buffer = io.BytesIO()
            pil_image.save(buffer, format="PNG", optimize=True)
            return buffer.getvalue()
        finally:
            page.close()
    finally:
        doc.close()


def build_zip_bytes(items: Iterable[tuple[str, bytes]]) -> bytes:
    """Agrupa múltiplos PDFs em um arquivo ZIP em memória evitando nomes duplicados."""
    buffer = io.BytesIO()
    seen: dict[str, int] = {}
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in items:
            final_name = name
            if name in seen:
                seen[name] += 1
                stem, dot, ext = name.rpartition(".")
                final_name = f"{stem}_{seen[name]}{dot}{ext}" if dot else f"{name}_{seen[name]}"
            else:
                seen[name] = 0
            zf.writestr(final_name, data)
    return buffer.getvalue()
