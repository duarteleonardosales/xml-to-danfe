"""Conversão de XMLs fiscais brasileiros em PDF usando BrazilFiscalReport."""

from __future__ import annotations

import io
import re
import warnings
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from brazilfiscalreport.dacce import DaCCe
from brazilfiscalreport.dacte import Dacte, DacteConfig, Margins as DacteMargins
from brazilfiscalreport.dacte.config import (
    DecimalConfig as DacteDecimalConfig,
    FontType as DacteFontType,
    ReceiptPosition as DacteReceiptPosition,
)
from brazilfiscalreport.damdfe import Damdfe, DamdfeConfig, Margins as DamdfeMargins
from brazilfiscalreport.damdfe.config import (
    DecimalConfig as DamdfeDecimalConfig,
    FontType as DamdfeFontType,
)
from brazilfiscalreport.danfce import Danfce, DanfceConfig, Margins as DanfceMargins
from brazilfiscalreport.danfce.config import (
    DecimalConfig as DanfceDecimalConfig,
    FontType as DanfceFontType,
)
from brazilfiscalreport.danfe import (
    Danfe,
    DanfeConfig,
    DanfeEtiqueta,
    DanfeEtiquetaConfig,
    DanfeLayout,
    DecimalConfig,
    FontSize,
    FontType,
    FooterStamp,
    InvoiceDisplay,
    Margins,
    ProductDescriptionConfig,
    ReceiptPosition,
    TaxConfiguration,
)
from brazilfiscalreport.danfe.danfe import resolve_layout
from brazilfiscalreport.danfse import Danfse, DanfseConfig, Margins as DanfseMargins
from brazilfiscalreport.danfse.config import (
    DecimalConfig as DanfseDecimalConfig,
    FontType as DanfseFontType,
)


class ConversionError(Exception):
    """Erro amigável durante leitura ou conversão de um XML fiscal."""

    def __init__(self, message: str, detail: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


@dataclass
class RenderOptions:
    """Opções de personalização expostas na interface."""

    logo_bytes: Optional[bytes] = None
    danfe_mode: str = "standard"  # "standard" | "label"
    danfe_layout: str = "auto"  # "auto" | "nt_2026_010" | "moc_7_0"
    receipt_pos: str = "top"  # "top" | "bottom" | "left"
    carrier_receipt: bool = False
    font_type: str = "Times"  # "Times" | "Courier"
    font_size: str = "small"  # "small" | "big"
    margin_top: float = 5.0
    margin_right: float = 5.0
    margin_bottom: float = 5.0
    margin_left: float = 5.0
    price_precision: int = 2
    quantity_precision: int = 2
    tax_configuration: str = "standard"  # "standard" | "icms_st" | "without_ipi"
    display_pis_cofins: bool = False
    invoice_display: str = "full"  # "full" | "duplicates_only"
    watermark_cancelled: bool = False
    infcpl_semicolon_newline: bool = False
    display_anp: bool = False
    display_anvisa: bool = False
    display_xped: bool = False
    display_additional_info: bool = True
    footer_stamp_text: str = ""
    label_width: int = 100
    label_height: int = 150
    label_display_items: bool = False


@dataclass
class DocumentMetadata:
    """Resumo extraído do XML para exibição rápida na interface."""

    doc_type: str  # "nfe" | "nfce" | "cce" | "cte" | "mdfe" | "nfse"
    doc_label: str  # "DANFE (NF-e)", etc.
    access_key: str = ""
    number: str = ""
    series: str = ""
    issue_date: str = ""
    issuer_name: str = ""
    issuer_doc: str = ""
    recipient_name: str = ""
    recipient_doc: str = ""
    total_value: Optional[float] = None
    layout_used: str = ""
    environment: str = ""  # "Produção" | "Homologação"
    protocol: str = ""


@dataclass
class ConversionResult:
    """Resultado completo da conversão de um arquivo XML."""

    filename: str
    pdf_filename: str
    pdf_bytes: bytes
    metadata: DocumentMetadata
    warnings: list[str] = field(default_factory=list)


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _find_first(elem: ET.Element, *path_names: str) -> Optional[ET.Element]:
    """Busca o primeiro descendente seguindo uma sequência de local-names."""
    if not path_names:
        return elem
    target = path_names[0]
    for child in elem.iter():
        if _strip_ns(child.tag) == target:
            if len(path_names) == 1:
                return child
            found = _find_child_path(child, path_names[1:])
            if found is not None:
                return found
    return None


def _find_child_path(elem: ET.Element, path_names: tuple[str, ...]) -> Optional[ET.Element]:
    current = elem
    for name in path_names:
        next_elem = None
        for child in current:
            if _strip_ns(child.tag) == name:
                next_elem = child
                break
        if next_elem is None:
            return None
        current = next_elem
    return current


def _find_text(elem: ET.Element, *path_names: str) -> str:
    node = _find_first(elem, *path_names)
    if node is not None and node.text:
        return node.text.strip()
    return ""


def decode_xml_bytes(raw_bytes: bytes) -> str:
    """Decodifica XML respeitando a declaração de encoding ou fallbacks comuns no Brasil."""
    if not raw_bytes or not raw_bytes.strip():
        raise ConversionError("O arquivo XML está vazio.")

    header = raw_bytes[:200].decode("ascii", errors="ignore")
    match = re.search(r'encoding=["\']([^"\']+)["\']', header, re.IGNORECASE)
    candidates = []
    if match:
        candidates.append(match.group(1))
    candidates.extend(["utf-8-sig", "utf-8", "iso-8859-1", "cp1252"])

    for enc in candidates:
        try:
            text = raw_bytes.decode(enc)
            # Remove BOM residual se houver
            return text.lstrip("\ufeff").strip()
        except (LookupError, UnicodeDecodeError):
            continue

    raise ConversionError("Não foi possível decodificar o arquivo XML (encoding desconhecido).")


def _format_iso_date(value: str) -> str:
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        try:
            dt = datetime.strptime(value[:10], "%Y-%m-%d")
            return dt.strftime("%d/%m/%Y")
        except ValueError:
            return value


def _format_doc_number(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 14:
        return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"
    if len(digits) == 11:
        return f"{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}"
    return value


def format_access_key(key: str) -> str:
    digits = re.sub(r"\D", "", key or "")
    if not digits:
        return key
    return " ".join(digits[i : i + 4] for i in range(0, len(digits), 4))


def format_brl(value: Optional[float]) -> str:
    if value is None:
        return "—"
    formatted = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatted}"


def _parse_float(value: str) -> Optional[float]:
    if not value:
        return None
    try:
        return float(value.replace(",", "."))
    except ValueError:
        return None


def _env_label(tp_amb: str) -> str:
    if tp_amb == "1":
        return "Produção"
    if tp_amb == "2":
        return "Homologação"
    return ""


def parse_xml_metadata(xml_text: str) -> tuple[ET.Element, DocumentMetadata]:
    """Valida a sintaxe XML, detecta o tipo de documento e extrai metadados principais."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ConversionError(
            "O arquivo enviado não é um XML válido. Verifique se ele não está corrompido ou truncado.",
            detail=str(exc),
        ) from exc

    root_name = _strip_ns(root.tag)

    # CC-e (Carta de Correção Eletrônica)
    if root_name in ("procEventoNFe", "evento", "retEvento"):
        tp_evento = _find_text(root, "infEvento", "tpEvento")
        if tp_evento == "110110" or _find_first(root, "detEvento", "xCorrecao") is not None:
            key = _find_text(root, "infEvento", "chNFe")
            seq = _find_text(root, "infEvento", "nSeqEvento")
            return root, DocumentMetadata(
                doc_type="cce",
                doc_label="DACCe (Carta de Correção)",
                access_key=key,
                number=f"Seq. {seq}" if seq else "",
                issue_date=_format_iso_date(_find_text(root, "infEvento", "dhEvento")),
                issuer_doc=_format_doc_number(_find_text(root, "infEvento", "CNPJ")),
                environment=_env_label(_find_text(root, "infEvento", "tpAmb")),
                protocol=_find_text(root, "infEvento", "nProt"),
            )
        raise ConversionError(
            "Este XML é um evento fiscal (ex.: cancelamento ou manifestação), não uma NF-e ou CC-e suportada."
        )

    # NF-e / NFC-e
    inf_nfe = _find_first(root, "infNFe")
    if inf_nfe is not None:
        mod = _find_text(inf_nfe, "ide", "mod")
        key = re.sub(r"^NFe", "", inf_nfe.attrib.get("Id", "")) or _find_text(root, "protNFe", "infProt", "chNFe")
        issuer_doc = _find_text(inf_nfe, "emit", "CNPJ") or _find_text(inf_nfe, "emit", "CPF")
        dest_doc = _find_text(inf_nfe, "dest", "CNPJ") or _find_text(inf_nfe, "dest", "CPF")
        issue_raw = _find_text(inf_nfe, "ide", "dhEmi") or _find_text(inf_nfe, "ide", "dEmi")
        is_nfce = mod == "65"
        return root, DocumentMetadata(
            doc_type="nfce" if is_nfce else "nfe",
            doc_label="DANFCe (NFC-e)" if is_nfce else "DANFE (NF-e)",
            access_key=key,
            number=_find_text(inf_nfe, "ide", "nNF"),
            series=_find_text(inf_nfe, "ide", "serie"),
            issue_date=_format_iso_date(issue_raw),
            issuer_name=_find_text(inf_nfe, "emit", "xNome"),
            issuer_doc=_format_doc_number(issuer_doc),
            recipient_name=_find_text(inf_nfe, "dest", "xNome"),
            recipient_doc=_format_doc_number(dest_doc),
            total_value=_parse_float(_find_text(inf_nfe, "total", "ICMSTot", "vNF")),
            environment=_env_label(_find_text(inf_nfe, "ide", "tpAmb")),
            protocol=_find_text(root, "protNFe", "infProt", "nProt"),
        )

    # CT-e
    inf_cte = _find_first(root, "infCte")
    if inf_cte is not None:
        key = re.sub(r"^CTe", "", inf_cte.attrib.get("Id", "")) or _find_text(root, "protCTe", "infProt", "chCTe")
        return root, DocumentMetadata(
            doc_type="cte",
            doc_label="DACTE (CT-e)",
            access_key=key,
            number=_find_text(inf_cte, "ide", "nCT"),
            series=_find_text(inf_cte, "ide", "serie"),
            issue_date=_format_iso_date(_find_text(inf_cte, "ide", "dhEmi")),
            issuer_name=_find_text(inf_cte, "emit", "xNome"),
            issuer_doc=_format_doc_number(_find_text(inf_cte, "emit", "CNPJ")),
            recipient_name=_find_text(inf_cte, "dest", "xNome"),
            recipient_doc=_format_doc_number(_find_text(inf_cte, "dest", "CNPJ") or _find_text(inf_cte, "dest", "CPF")),
            total_value=_parse_float(_find_text(inf_cte, "vPrest", "vTPrest")),
            environment=_env_label(_find_text(inf_cte, "ide", "tpAmb")),
            protocol=_find_text(root, "protCTe", "infProt", "nProt"),
        )

    # MDF-e
    inf_mdfe = _find_first(root, "infMDFe")
    if inf_mdfe is not None:
        key = re.sub(r"^MDFe", "", inf_mdfe.attrib.get("Id", "")) or _find_text(root, "protMDFe", "infProt", "chMDFe")
        return root, DocumentMetadata(
            doc_type="mdfe",
            doc_label="DAMDFE (MDF-e)",
            access_key=key,
            number=_find_text(inf_mdfe, "ide", "nMDF"),
            series=_find_text(inf_mdfe, "ide", "serie"),
            issue_date=_format_iso_date(_find_text(inf_mdfe, "ide", "dhEmi")),
            issuer_name=_find_text(inf_mdfe, "emit", "xNome"),
            issuer_doc=_format_doc_number(_find_text(inf_mdfe, "emit", "CNPJ")),
            total_value=_parse_float(_find_text(inf_mdfe, "tot", "vCarga")),
            environment=_env_label(_find_text(inf_mdfe, "ide", "tpAmb")),
            protocol=_find_text(root, "protMDFe", "infProt", "nProt"),
        )

    # NFS-e (padrão nacional)
    inf_nfse = _find_first(root, "infNFSe")
    if inf_nfse is not None or root_name in ("NFSe", "CompNfse"):
        return root, DocumentMetadata(
            doc_type="nfse",
            doc_label="DANFSe (NFS-e)",
            access_key=re.sub(r"^NFS", "", inf_nfse.attrib.get("Id", "")) if inf_nfse is not None else "",
            number=_find_text(root, "nNFSe") or _find_text(root, "Numero"),
            issue_date=_format_iso_date(_find_text(root, "dhProc") or _find_text(root, "DataEmissao")),
            issuer_name=_find_text(root, "emit", "xNome") or _find_text(root, "RazaoSocial"),
            issuer_doc=_format_doc_number(_find_text(root, "emit", "CNPJ") or _find_text(root, "emit", "CPF")),
            recipient_name=_find_text(root, "toma", "xNome"),
            total_value=_parse_float(_find_text(root, "vLiq") or _find_text(root, "vServ")),
        )

    raise ConversionError(
        "Tipo de XML fiscal não reconhecido. Envie um XML válido de NF-e, NFC-e, CC-e, CT-e, MDF-e ou NFS-e.",
        detail=f"Elemento raiz encontrado: <{root_name}>",
    )


def _safe_logo_buffer(logo_bytes: Optional[bytes]) -> Optional[io.BytesIO]:
    if not logo_bytes:
        return None
    return io.BytesIO(logo_bytes)


def _build_pdf_filename(original_name: str, metadata: DocumentMetadata) -> str:
    base = re.sub(r"\.xml$", "", original_name, flags=re.IGNORECASE)
    base = re.sub(r"[^\w\-.]+", "_", base).strip("_") or "documento"
    prefix_map = {
        "nfe": "DANFE",
        "nfce": "DANFCE",
        "cce": "DACCE",
        "cte": "DACTE",
        "mdfe": "DAMDFE",
        "nfse": "DANFSE",
    }
    prefix = prefix_map.get(metadata.doc_type, "DOC")
    if base.upper().startswith(prefix):
        return f"{base}.pdf"
    if metadata.number and metadata.doc_type in ("nfe", "nfce", "cte", "mdfe"):
        return f"{prefix}_{metadata.number}_{base}.pdf"
    return f"{prefix}_{base}.pdf"


def _danfe_layout_enum(value: str) -> DanfeLayout:
    return {
        "auto": DanfeLayout.AUTO,
        "nt_2026_010": DanfeLayout.NT_2026_010,
        "moc_7_0": DanfeLayout.MOC_7_0,
    }.get(value, DanfeLayout.AUTO)


def _receipt_pos_enum(value: str) -> ReceiptPosition:
    return {
        "top": ReceiptPosition.TOP,
        "bottom": ReceiptPosition.BOTTOM,
        "left": ReceiptPosition.LEFT,
    }.get(value, ReceiptPosition.TOP)


def _tax_config_enum(value: str) -> TaxConfiguration:
    return {
        "standard": TaxConfiguration.STANDARD_ICMS_IPI,
        "icms_st": TaxConfiguration.ICMS_ST,
        "without_ipi": TaxConfiguration.WITHOUT_IPI,
    }.get(value, TaxConfiguration.STANDARD_ICMS_IPI)


def _invoice_display_enum(value: str) -> InvoiceDisplay:
    return {
        "full": InvoiceDisplay.FULL_DETAILS,
        "duplicates_only": InvoiceDisplay.DUPLICATES_ONLY,
    }.get(value, InvoiceDisplay.FULL_DETAILS)


def _font_type_enum(value: str) -> FontType:
    return FontType.COURIER if value == "Courier" else FontType.TIMES


def _font_size_enum(value: str) -> FontSize:
    return FontSize.BIG if value == "big" else FontSize.SMALL


def convert_xml_bytes(
    filename: str,
    raw_bytes: bytes,
    options: Optional[RenderOptions] = None,
) -> ConversionResult:
    """Converte os bytes de um XML fiscal em PDF em memória."""
    opts = options or RenderOptions()
    xml_text = decode_xml_bytes(raw_bytes)
    _, metadata = parse_xml_metadata(xml_text)
    captured_warnings: list[str] = []

    try:
        with warnings.catch_warnings(record=True) as w_list:
            warnings.simplefilter("always")

            if metadata.doc_type == "nfe":
                if opts.danfe_mode == "label":
                    cfg = DanfeEtiquetaConfig(
                        paper_width=opts.label_width,
                        paper_height=opts.label_height,
                        margins=Margins(
                            top=min(opts.margin_top, 10),
                            right=min(opts.margin_right, 10),
                            bottom=min(opts.margin_bottom, 10),
                            left=min(opts.margin_left, 10),
                        ),
                        font_type=_font_type_enum(opts.font_type),
                        logo=_safe_logo_buffer(opts.logo_bytes),
                        display_items=opts.label_display_items,
                        watermark_cancelled=opts.watermark_cancelled,
                    )
                    pdf = DanfeEtiqueta(xml=xml_text, config=cfg)
                    metadata.layout_used = f"Etiqueta {opts.label_width}×{opts.label_height} mm"
                else:
                    chosen_layout = _danfe_layout_enum(opts.danfe_layout)
                    resolved = resolve_layout(xml_text, chosen_layout)
                    footer_stamp = FooterStamp(text=opts.footer_stamp_text.strip()) if opts.footer_stamp_text.strip() else FooterStamp()
                    cfg = DanfeConfig(
                        logo=_safe_logo_buffer(opts.logo_bytes),
                        margins=Margins(
                            top=opts.margin_top,
                            right=opts.margin_right,
                            bottom=opts.margin_bottom,
                            left=opts.margin_left,
                        ),
                        receipt_pos=_receipt_pos_enum(opts.receipt_pos),
                        carrier_receipt=opts.carrier_receipt,
                        decimal_config=DecimalConfig(
                            price_precision=opts.price_precision,
                            quantity_precision=opts.quantity_precision,
                        ),
                        tax_configuration=_tax_config_enum(opts.tax_configuration),
                        invoice_display=_invoice_display_enum(opts.invoice_display),
                        font_type=_font_type_enum(opts.font_type),
                        font_size=_font_size_enum(opts.font_size),
                        display_pis_cofins=opts.display_pis_cofins,
                        watermark_cancelled=opts.watermark_cancelled,
                        infcpl_semicolon_newline=opts.infcpl_semicolon_newline,
                        product_description_config=ProductDescriptionConfig(
                            display_anp=opts.display_anp,
                            display_anvisa=opts.display_anvisa,
                            display_xped=opts.display_xped,
                            display_additional_info=opts.display_additional_info,
                        ),
                        footer_stamp=footer_stamp,
                        layout=resolved,
                    )
                    pdf = Danfe(xml=xml_text, config=cfg)
                    metadata.layout_used = "NT 2026.010" if resolved == DanfeLayout.NT_2026_010 else "MOC 7.0"

            elif metadata.doc_type == "nfce":
                cfg = DanfceConfig(
                    margins=DanfceMargins(
                        top=opts.margin_top,
                        right=opts.margin_right,
                        bottom=opts.margin_bottom,
                        left=opts.margin_left,
                    ),
                    decimal_config=DanfceDecimalConfig(
                        price_precision=opts.price_precision,
                        quantity_precision=opts.quantity_precision,
                    ),
                    font_type=DanfceFontType.COURIER if opts.font_type == "Courier" else DanfceFontType.TIMES,
                    logo=_safe_logo_buffer(opts.logo_bytes),
                    watermark_cancelled=opts.watermark_cancelled,
                )
                pdf = Danfce(xml=xml_text, config=cfg)
                metadata.layout_used = "Bobina 80 mm"

            elif metadata.doc_type == "cce":
                pdf = DaCCe(xml=xml_text, image=_safe_logo_buffer(opts.logo_bytes))
                metadata.layout_used = "Evento CC-e"

            elif metadata.doc_type == "cte":
                rpos = {
                    "top": DacteReceiptPosition.TOP,
                    "bottom": DacteReceiptPosition.BOTTOM,
                    "left": DacteReceiptPosition.LEFT,
                }.get(opts.receipt_pos, DacteReceiptPosition.TOP)
                cfg = DacteConfig(
                    logo=_safe_logo_buffer(opts.logo_bytes),
                    margins=DacteMargins(
                        top=opts.margin_top,
                        right=opts.margin_right,
                        bottom=opts.margin_bottom,
                        left=opts.margin_left,
                    ),
                    receipt_pos=rpos,
                    decimal_config=DacteDecimalConfig(
                        price_precision=opts.price_precision,
                        quantity_precision=opts.quantity_precision,
                    ),
                    font_type=DacteFontType.COURIER if opts.font_type == "Courier" else DacteFontType.TIMES,
                    watermark_cancelled=opts.watermark_cancelled,
                )
                pdf = Dacte(xml=xml_text, config=cfg)
                metadata.layout_used = "Padrão A4"

            elif metadata.doc_type == "mdfe":
                cfg = DamdfeConfig(
                    logo=_safe_logo_buffer(opts.logo_bytes),
                    margins=DamdfeMargins(
                        top=opts.margin_top,
                        right=opts.margin_right,
                        bottom=opts.margin_bottom,
                        left=opts.margin_left,
                    ),
                    decimal_config=DamdfeDecimalConfig(
                        price_precision=opts.price_precision,
                        quantity_precision=opts.quantity_precision,
                    ),
                    font_type=DamdfeFontType.COURIER if opts.font_type == "Courier" else DamdfeFontType.TIMES,
                )
                pdf = Damdfe(xml=xml_text, config=cfg)
                metadata.layout_used = "Padrão A4"

            elif metadata.doc_type == "nfse":
                cfg = DanfseConfig(
                    margins=DanfseMargins(
                        top=opts.margin_top,
                        right=opts.margin_right,
                        bottom=opts.margin_bottom,
                        left=opts.margin_left,
                    ),
                    decimal_config=DanfseDecimalConfig(
                        price_precision=opts.price_precision,
                        quantity_precision=opts.quantity_precision,
                    ),
                    font_type=DanfseFontType.HELVETICA,
                    watermark_cancelled=opts.watermark_cancelled,
                )
                pdf = Danfse(xml=xml_text, config=cfg)
                metadata.layout_used = "Nacional A4"

            else:
                raise ConversionError(f"Tipo de documento não suportado: {metadata.doc_type}")

            pdf_output = pdf.output()
            if not pdf_output:
                raise ConversionError("A biblioteca não retornou bytes de PDF.")
            pdf_bytes = bytes(pdf_output)

            for item in w_list:
                msg = str(item.message)
                if msg and msg not in captured_warnings:
                    captured_warnings.append(msg)

    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError(
            f"Não foi possível gerar o PDF para {metadata.doc_label}. "
            "Verifique se o XML está completo (com emitente, itens e totais) e no padrão oficial da SEFAZ.",
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc

    return ConversionResult(
        filename=filename,
        pdf_filename=_build_pdf_filename(filename, metadata),
        pdf_bytes=pdf_bytes,
        metadata=metadata,
        warnings=captured_warnings,
    )
