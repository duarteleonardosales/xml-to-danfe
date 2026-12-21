"""Aplicação web Streamlit para conversão de XML fiscal em DANFE PDF."""

from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path

import streamlit as st

from core.converter import (
    ConversionError,
    ConversionResult,
    RenderOptions,
    convert_xml_bytes,
    format_access_key,
    format_brl,
)
from core.preview import build_zip_bytes, count_pdf_pages, render_pdf_page_png

BASE_DIR = Path(__file__).resolve().parent
CSS_PATH = BASE_DIR / "assets" / "styles.css"
SAMPLE_XML_PATH = BASE_DIR / "samples" / "exemplo_nfe.xml"

st.set_page_config(
    page_title="XML para DANFE · Conversor Fiscal",
    page_icon="🧾",
    layout="wide",
    initial_sidebar_state="expanded",
)


def load_css() -> None:
    if CSS_PATH.exists():
        css = CSS_PATH.read_text(encoding="utf-8")
        st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


@st.cache_data(show_spinner=False, max_entries=64)
def cached_page_count(pdf_hash: str, pdf_bytes: bytes) -> int:
    return count_pdf_pages(pdf_bytes)


@st.cache_data(show_spinner=False, max_entries=128)
def cached_render_page(pdf_hash: str, pdf_bytes: bytes, page_index: int, scale: float) -> bytes:
    return render_pdf_page_png(pdf_bytes, page_index=page_index, scale=scale)


def render_copy_key_widget(access_key: str) -> None:
    """Widget em HTML/JS para exibir e copiar a chave de acesso com feedback instantâneo."""
    formatted = format_access_key(access_key)
    raw_js = json.dumps(access_key).replace("</", "<\\/")
    formatted_html = html.escape(formatted)
    widget_html = f"""
    <!DOCTYPE html>
    <html lang="pt-BR">
    <head>
      <meta charset="utf-8" />
      <style>
        body {{
          margin: 0;
          padding: 0;
          font-family: -apple-system, BlinkMacSystemFont, 'Inter', 'Segoe UI', sans-serif;
          background: transparent;
        }}
        .key-box {{
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
          background: #F8FAFC;
          border: 1px solid #E2E8F0;
          border-radius: 10px;
          padding: 8px 10px 8px 12px;
        }}
        .key-meta {{
          min-width: 0;
          flex: 1;
        }}
        .key-label {{
          font-size: 10px;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.05em;
          color: #64748B;
          margin-bottom: 2px;
        }}
        .key-value {{
          font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace;
          font-size: 12px;
          font-weight: 600;
          color: #0F172A;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }}
        .copy-btn {{
          flex-shrink: 0;
          border: 1px solid #CCFBF1;
          background: #F0FDFA;
          color: #0F766E;
          border-radius: 8px;
          padding: 6px 11px;
          font-size: 12px;
          font-weight: 600;
          cursor: pointer;
          transition: all 0.15s ease;
        }}
        .copy-btn:hover {{
          background: #CCFBF1;
        }}
        .copy-btn.copied {{
          background: #0F766E;
          border-color: #0F766E;
          color: #FFFFFF;
        }}
      </style>
    </head>
    <body>
      <div class="key-box">
        <div class="key-meta">
          <div class="key-label">Chave de Acesso</div>
          <div class="key-value" title="{formatted_html}">{formatted_html}</div>
        </div>
        <button id="btnCopy" class="copy-btn" type="button">Copiar</button>
      </div>
      <script>
        const btn = document.getElementById('btnCopy');
        const value = {raw_js};
        btn.addEventListener('click', async () => {{
          try {{
            if (navigator.clipboard && window.isSecureContext) {{
              await navigator.clipboard.writeText(value);
            }} else {{
              const ta = document.createElement('textarea');
              ta.value = value;
              ta.style.position = 'fixed';
              ta.style.opacity = '0';
              document.body.appendChild(ta);
              ta.focus();
              ta.select();
              document.execCommand('copy');
              document.body.removeChild(ta);
            }}
            btn.textContent = 'Copiado!';
            btn.classList.add('copied');
            setTimeout(() => {{
              btn.textContent = 'Copiar';
              btn.classList.remove('copied');
            }}, 1800);
          }} catch (e) {{
            btn.textContent = 'Falhou';
            setTimeout(() => (btn.textContent = 'Copiar'), 1500);
          }}
        }});
      </script>
    </body>
    </html>
    """
    st.iframe(widget_html, height=56, width="stretch")


def render_sidebar() -> RenderOptions:
    with st.sidebar:
        st.markdown(
            """
            <div class="sidebar-brand">
              <div class="sidebar-brand-icon">DF</div>
              <div>
                <div class="sidebar-brand-title">XML → DANFE</div>
                <div class="sidebar-brand-sub">Configurações do PDF</div>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        logo_file = st.file_uploader(
            "Logo da empresa (opcional)",
            type=["png", "jpg", "jpeg"],
            help="A imagem é inserida apenas em memória no topo do documento.",
        )
        logo_bytes = logo_file.getvalue() if logo_file is not None else None
        if logo_bytes:
            st.image(logo_bytes, caption="Prévia da logo", width=160)

        st.markdown("##### Formato principal")
        danfe_mode_label = st.radio(
            "Modo do DANFE (NF-e)",
            options=["Padrão (A4)", "Etiqueta / Simplificado"],
            horizontal=False,
            help="Escolha A4 para DANFE completo ou Etiqueta (100×150 mm) para impressão térmica.",
        )
        danfe_mode = "label" if "Etiqueta" in danfe_mode_label else "standard"

        layout_choice = "auto"
        receipt_pos = "top"
        label_width = 100
        label_height = 150
        label_display_items = False

        if danfe_mode == "standard":
            layout_map = {
                "Automático (Recomendado)": "auto",
                "NT 2026.010 (Novo padrão)": "nt_2026_010",
                "MOC 7.0 (Legado)": "moc_7_0",
            }
            layout_label = st.selectbox(
                "Layout do DANFE",
                options=list(layout_map.keys()),
                index=0,
                help="No modo automático, a data de emissão do XML define entre MOC 7.0 e NT 2026.010.",
            )
            layout_choice = layout_map[layout_label]

            receipt_map = {
                "Topo": "top",
                "Rodapé": "bottom",
                "Esquerda": "left",
            }
            receipt_label = st.selectbox(
                "Posição do canhoto",
                options=list(receipt_map.keys()),
                index=0,
            )
            receipt_pos = receipt_map[receipt_label]
        else:
            c1, c2 = st.columns(2)
            with c1:
                label_width = int(st.number_input("Largura (mm)", min_value=50, max_value=210, value=100, step=5))
            with c2:
                label_height = int(st.number_input("Altura (mm)", min_value=50, max_value=297, value=150, step=5))
            label_display_items = st.checkbox("Listar itens na etiqueta", value=False)

        watermark_cancelled = st.checkbox(
            'Marca d\'água "CANCELADA"',
            value=False,
            help="Adiciona uma marca d'água diagonal caso o documento tenha sido cancelado.",
        )

        with st.expander("Opções avançadas", expanded=False):
            font_type = st.selectbox("Fonte", options=["Times", "Courier"], index=0)
            font_size_label = st.selectbox("Tamanho da fonte", options=["Padrão", "Grande"], index=0)
            font_size = "big" if font_size_label == "Grande" else "small"

            st.caption("Margens (mm)")
            mc1, mc2 = st.columns(2)
            with mc1:
                margin_top = float(st.number_input("Superior", min_value=2.0, max_value=25.0, value=5.0, step=1.0))
                margin_left = float(st.number_input("Esquerda", min_value=2.0, max_value=25.0, value=5.0, step=1.0))
            with mc2:
                margin_bottom = float(st.number_input("Inferior", min_value=2.0, max_value=25.0, value=5.0, step=1.0))
                margin_right = float(st.number_input("Direita", min_value=2.0, max_value=25.0, value=5.0, step=1.0))

            dc1, dc2 = st.columns(2)
            with dc1:
                price_precision = int(st.number_input("Decimais preço", min_value=2, max_value=6, value=2))
            with dc2:
                quantity_precision = int(st.number_input("Decimais qtd.", min_value=0, max_value=4, value=2))

            tax_map = {
                "Padrão (ICMS e IPI)": "standard",
                "Somente ICMS ST": "icms_st",
                "Sem campos de IPI": "without_ipi",
            }
            tax_cfg = tax_map[st.selectbox("Impostos exibidos", options=list(tax_map.keys()), index=0)]

            inv_map = {
                "Completo (fatura + duplicatas)": "full",
                "Apenas duplicatas": "duplicates_only",
            }
            invoice_display = inv_map[st.selectbox("Quadro de faturas", options=list(inv_map.keys()), index=0)]

            display_pis_cofins = st.checkbox("Exibir PIS e COFINS", value=False)
            carrier_receipt = st.checkbox("Exibir canhoto da transportadora", value=False)
            infcpl_semicolon_newline = st.checkbox('Quebrar linha em ";" (infCpl)', value=False)
            display_additional_info = st.checkbox("Info adicional nos itens", value=True)
            display_anp = st.checkbox("Exibir ANP (combustíveis)", value=False)
            display_anvisa = st.checkbox("Exibir ANVISA (medicamentos)", value=False)
            display_xped = st.checkbox("Exibir pedido (xPed)", value=False)
            footer_stamp_text = st.text_input(
                "Carimbo no rodapé (opcional)",
                placeholder="Ex.: Conferido pelo setor fiscal",
            )

        st.markdown(
            """
            <div class="privacy-pill">
              <span><strong>Privacidade:</strong> seus arquivos XML são processados apenas em memória e nunca são salvos.</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        return RenderOptions(
            logo_bytes=logo_bytes,
            danfe_mode=danfe_mode,
            danfe_layout=layout_choice,
            receipt_pos=receipt_pos,
            carrier_receipt=carrier_receipt,
            font_type=font_type,
            font_size=font_size,
            margin_top=margin_top,
            margin_right=margin_right,
            margin_bottom=margin_bottom,
            margin_left=margin_left,
            price_precision=price_precision,
            quantity_precision=quantity_precision,
            tax_configuration=tax_cfg,
            display_pis_cofins=display_pis_cofins,
            invoice_display=invoice_display,
            watermark_cancelled=watermark_cancelled,
            infcpl_semicolon_newline=infcpl_semicolon_newline,
            display_anp=display_anp,
            display_anvisa=display_anvisa,
            display_xped=display_xped,
            display_additional_info=display_additional_info,
            footer_stamp_text=footer_stamp_text,
            label_width=label_width,
            label_height=label_height,
            label_display_items=label_display_items,
        )


def render_hero() -> None:
    st.markdown(
        """
        <div class="hero-card">
          <div class="hero-badge">Conversor Fiscal Gratuito · BrazilFiscalReport</div>
          <h1 class="hero-title">Converta XML em DANFE em segundos</h1>
          <p class="hero-subtitle">
            Envie um ou vários arquivos XML fiscais, personalize logo, layout e canhoto na barra lateral,
            visualize o resultado na hora e baixe o PDF pronto para impressão ou envio.
          </p>
          <div class="hero-chips">
            <span class="hero-chip">NF-e → DANFE (A4 e Etiqueta)</span>
            <span class="hero-chip">NT 2026.010 e MOC 7.0</span>
            <span class="hero-chip">NFC-e · CC-e · CT-e · MDF-e · NFS-e</span>
            <span class="hero-chip">Conversão em lote + ZIP</span>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_empty_state() -> None:
    st.markdown(
        """
        <div class="info-grid">
          <div class="feature-card">
            <div class="feature-icon">01</div>
            <div class="feature-title">Envie seus arquivos XML</div>
            <div class="feature-desc">
              Arraste um ou vários arquivos <code>.xml</code> acima. O sistema detecta automaticamente
              NF-e, NFC-e, CC-e, CT-e, MDF-e e NFS-e.
            </div>
          </div>
          <div class="feature-card">
            <div class="feature-icon">02</div>
            <div class="feature-title">Personalize se quiser</div>
            <div class="feature-desc">
              Adicione sua logo, alterne entre A4 e etiqueta térmica, escolha a posição do canhoto
              ou ative a marca d'água de cancelada.
            </div>
          </div>
          <div class="feature-card">
            <div class="feature-icon">03</div>
            <div class="feature-title">Visualize e baixe</div>
            <div class="feature-desc">
              Confira cada página diretamente no navegador com alta nitidez, copie a chave de acesso
              e baixe em PDF ou tudo em um único ZIP.
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_metadata_card(result: ConversionResult) -> None:
    meta = result.metadata
    badges = [f'<span class="doc-badge">{html.escape(meta.doc_label)}</span>']
    if meta.layout_used:
        badges.append(f'<span class="doc-badge doc-badge-slate">{html.escape(meta.layout_used)}</span>')
    if meta.environment == "Homologação":
        badges.append('<span class="doc-badge doc-badge-amber">Homologação</span>')

    num_series = " / ".join(filter(None, [meta.number, f"Série {meta.series}" if meta.series else ""])) or "—"
    issuer_html = html.escape(meta.issuer_name or "—")
    issuer_doc_html = f'<div class="meta-item-sub">{html.escape(meta.issuer_doc)}</div>' if meta.issuer_doc else ""
    dest_html = html.escape(meta.recipient_name or "—")
    dest_doc_html = f'<div class="meta-item-sub">{html.escape(meta.recipient_doc)}</div>' if meta.recipient_doc else ""
    value_html = html.escape(format_brl(meta.total_value))
    date_html = html.escape(meta.issue_date or "—")

    st.markdown(
        f"""
        <div class="doc-summary-card">
          <div class="doc-header-row">
            <div style="display:flex;flex-wrap:wrap;gap:6px;">{"".join(badges)}</div>
            <span class="meta-value-highlight">{value_html}</span>
          </div>
          <div class="meta-grid">
            <div>
              <div class="meta-item-label">Número / Série</div>
              <div class="meta-item-value">{html.escape(num_series)}</div>
            </div>
            <div>
              <div class="meta-item-label">Emissão</div>
              <div class="meta-item-value">{date_html}</div>
            </div>
            <div>
              <div class="meta-item-label">Emitente</div>
              <div class="meta-item-value">{issuer_html}</div>
              {issuer_doc_html}
            </div>
            <div>
              <div class="meta-item-label">Destinatário / Tomador</div>
              <div class="meta-item-value">{dest_html}</div>
              {dest_doc_html}
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if meta.access_key:
        render_copy_key_widget(meta.access_key)


def render_single_result(result: ConversionResult, key_prefix: str = "single") -> None:
    pdf_hash = hashlib.sha256(result.pdf_bytes).hexdigest()
    total_pages = cached_page_count(pdf_hash, result.pdf_bytes)
    size_kb = len(result.pdf_bytes) / 1024

    col_info, col_preview = st.columns([1.0, 1.15], gap="large")

    with col_info:
        render_metadata_card(result)

        st.download_button(
            label=f"Baixar PDF ({size_kb:.0f} KB · {total_pages} {'página' if total_pages == 1 else 'páginas'})",
            data=result.pdf_bytes,
            file_name=result.pdf_filename,
            mime="application/pdf",
            type="primary",
            width="stretch",
            key=f"dl_{key_prefix}_{pdf_hash[:10]}",
        )

        st.caption(f"Arquivo de saída: `{result.pdf_filename}`")

        if result.metadata.protocol:
            st.caption(f"Protocolo de autorização: `{result.metadata.protocol}`")

        if result.warnings:
            with st.expander(f"Avisos da geração ({len(result.warnings)})", expanded=False):
                for w in result.warnings:
                    st.write(f"- {w}")

    with col_preview:
        view_mode = "Página única"
        page_index = 0
        if total_pages > 1:
            p1, p2 = st.columns([1.2, 1])
            with p1:
                page_index = (
                    st.number_input(
                        f"Página (1 a {total_pages})",
                        min_value=1,
                        max_value=total_pages,
                        value=1,
                        step=1,
                        key=f"pg_{key_prefix}_{pdf_hash[:10]}",
                    )
                    - 1
                )
            with p2:
                view_mode = st.selectbox(
                    "Visualização",
                    options=["Página única", "Todas as páginas"],
                    key=f"vm_{key_prefix}_{pdf_hash[:10]}",
                )

        if view_mode == "Todas as páginas" and total_pages > 1:
            for idx in range(total_pages):
                png = cached_render_page(pdf_hash, result.pdf_bytes, idx, scale=1.7)
                st.caption(f"Página {idx + 1} de {total_pages}")
                with st.container(border=True):
                    st.image(png, width="stretch")
        else:
            png = cached_render_page(pdf_hash, result.pdf_bytes, page_index, scale=2.0)
            st.caption(f"Pré-visualização — Página {page_index + 1} de {total_pages}")
            with st.container(border=True):
                st.image(png, width="stretch")


def main() -> None:
    load_css()
    options = render_sidebar()
    render_hero()

    if "use_sample" not in st.session_state:
        st.session_state.use_sample = False

    uploaded_files = st.file_uploader(
        "Selecione ou arraste seus arquivos XML",
        type=["xml"],
        accept_multiple_files=True,
        help="Suporta múltiplos arquivos de uma vez. Limite de 25 MB por envio.",
    )

    # Ação rápida para testar com XML de exemplo
    files_to_process: list[tuple[str, bytes]] = []
    if uploaded_files:
        st.session_state.use_sample = False
        files_to_process = [(f.name, f.getvalue()) for f in uploaded_files]
    else:
        cta_col1, cta_col2 = st.columns([1.4, 2.6])
        with cta_col1:
            if SAMPLE_XML_PATH.exists():
                if st.button("Testar com XML de exemplo", width="stretch"):
                    st.session_state.use_sample = True
        with cta_col2:
            if st.session_state.use_sample and SAMPLE_XML_PATH.exists():
                if st.button("Limpar exemplo", width="content"):
                    st.session_state.use_sample = False
                    st.rerun()

        if st.session_state.use_sample and SAMPLE_XML_PATH.exists():
            files_to_process = [(SAMPLE_XML_PATH.name, SAMPLE_XML_PATH.read_bytes())]

    if not files_to_process:
        render_empty_state()
    else:
        results: list[ConversionResult] = []
        errors: list[tuple[str, ConversionError]] = []

        with st.spinner("Convertendo XML(s) em PDF..."):
            for name, raw in files_to_process:
                try:
                    results.append(convert_xml_bytes(name, raw, options=options))
                except ConversionError as exc:
                    errors.append((name, exc))

        if len(files_to_process) == 1:
            if results:
                st.success("Documento convertido com sucesso!")
                render_single_result(results[0], key_prefix="single")
            else:
                fname, err = errors[0]
                st.error(f"**{fname}:** {err.message}")
                if err.detail:
                    with st.expander("Detalhes técnicos"):
                        st.code(err.detail, language="text")
        else:
            # Modo Lote
            st.markdown(
                f"""
                <div class="kpi-row">
                  <div class="kpi-card">
                    <div class="kpi-label">Arquivos enviados</div>
                    <div class="kpi-val">{len(files_to_process)}</div>
                  </div>
                  <div class="kpi-card">
                    <div class="kpi-label">Convertidos</div>
                    <div class="kpi-val kpi-val-success">{len(results)}</div>
                  </div>
                  <div class="kpi-card">
                    <div class="kpi-label">Com erro</div>
                    <div class="kpi-val {'kpi-val-error' if errors else ''}">{len(errors)}</div>
                  </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            if results:
                zip_bytes = build_zip_bytes([(r.pdf_filename, r.pdf_bytes) for r in results])
                st.download_button(
                    label=f"Baixar todos em ZIP ({len(results)} PDFs · {len(zip_bytes) / 1024:.0f} KB)",
                    data=zip_bytes,
                    file_name="danfes_convertidos.zip",
                    mime="application/zip",
                    type="primary",
                    width="stretch",
                )

                tab_preview, tab_list = st.tabs(["Pré-visualização individual", "Lista para download"])

                with tab_preview:
                    labels = [
                        f"{idx + 1}. {r.filename} — {r.metadata.doc_label}"
                        + (f" #{r.metadata.number}" if r.metadata.number else "")
                        for idx, r in enumerate(results)
                    ]
                    selected_label = st.selectbox("Escolha o documento para visualizar", options=labels)
                    selected_idx = labels.index(selected_label)
                    render_single_result(results[selected_idx], key_prefix=f"batch_{selected_idx}")

                with tab_list:
                    for idx, r in enumerate(results):
                        row_l, row_m, row_r = st.columns([2.2, 1.3, 1.0])
                        with row_l:
                            st.markdown(f"**{r.pdf_filename}**  \n`{r.filename}`")
                        with row_m:
                            st.caption(
                                f"{r.metadata.doc_label} · {format_brl(r.metadata.total_value)}"
                            )
                        with row_r:
                            st.download_button(
                                label="Baixar PDF",
                                data=r.pdf_bytes,
                                file_name=r.pdf_filename,
                                mime="application/pdf",
                                width="stretch",
                                key=f"batch_row_{idx}_{r.pdf_filename}",
                            )
                        st.divider()

            if errors:
                st.warning(f"{len(errors)} arquivo(s) não puderam ser convertidos:")
                for fname, err in errors:
                    with st.expander(f"Erro em {fname}"):
                        st.write(err.message)
                        if err.detail:
                            st.code(err.detail, language="text")

    st.markdown(
        """
        <div class="app-footer">
          Feito com <a href="https://streamlit.io" target="_blank">Streamlit</a> e
          <a href="https://pypi.org/project/BrazilFiscalReport/" target="_blank">BrazilFiscalReport</a>.
          Processamento 100% em memória, sem armazenamento de dados fiscais.
        </div>
        """,
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
