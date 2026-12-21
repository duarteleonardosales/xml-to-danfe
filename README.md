# XML para DANFE — Conversor Fiscal em Streamlit

Aplicação web moderna e gratuita para converter arquivos **XML fiscais** em **PDF (DANFE)** utilizando a biblioteca [BrazilFiscalReport](https://pypi.org/project/BrazilFiscalReport/) e [Streamlit](https://streamlit.io/).

## Recursos

- **Auto-detecção de documentos fiscais**: NF-e (`DANFE`), NFC-e (`DANFCe`), CC-e (`DACCe`), CT-e (`DACTE`), MDF-e (`DAMDFE`) e NFS-e (`DANFSe`).
- **Suporte aos dois layouts do DANFE**: `NT 2026.010` (novo padrão) e `MOC 7.0` (legado), com seleção automática pela data de emissão do XML.
- **Modo Etiqueta / Simplificado** (`100×150 mm` configurável) para impressão térmica.
- **Personalização completa na barra lateral**: logo da empresa, posição do canhoto, marca d'água de cancelada, fonte, margens, casas decimais, impostos exibidos, PIS/COFINS e carimbo no rodapé.
- **Conversão em lote**: envie vários XMLs de uma vez, baixe individualmente ou tudo em um único `.zip`.
- **Pré-visualização nítida no navegador** (via `pypdfium2`, sem depender de plugin de PDF).
- **Botão de copiar chave de acesso** em JavaScript com feedback instantâneo.
- **XML de exemplo embutido** para testar com 1 clique (`samples/exemplo_nfe.xml`, sem valor fiscal).
- **Privacidade**: tudo é processado 100% em memória, sem salvar arquivos XML em disco.

## Estrutura do projeto

```text
xml-to-danfe/
├── .streamlit/config.toml   # Tema visual e configurações do servidor
├── assets/styles.css        # Estilos CSS customizados
├── core/
│   ├── converter.py         # Parsing, detecção e conversão XML → PDF
│   └── preview.py           # Renderização PNG das páginas e geração de ZIP
├── samples/
│   └── exemplo_nfe.xml      # NF-e fictícia de demonstração
├── tests/
│   └── test_converter.py    # Testes unitários do conversor
├── app.py                   # Interface Streamlit
└── requirements.txt         # Dependências para ambiente local e deploy
```

## Como testar localmente

1. Crie e ative um ambiente virtual Python (3.10+):
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```
   *(No Windows PowerShell: `.venv\Scripts\Activate.ps1`)*

2. Instale as dependências:
   ```bash
   pip install -r requirements.txt
   ```

3. Execute os testes unitários (opcional):
   ```bash
   python -m unittest discover -s tests
   ```

4. Inicie o aplicativo Streamlit:
   ```bash
   streamlit run app.py
   ```

O site abrirá em `http://localhost:8501`.

## Como fazer deploy gratuito no Streamlit Community Cloud

1. Suba este projeto para um repositório no **GitHub** (por exemplo: `https://github.com/duarteleonardosales/xml-to-danfe`):
   ```bash
   git add .
   git commit -m "feat: conversor XML para DANFE em Streamlit"
   git push -u origin main
   ```

2. Acesse [share.streamlit.io/deploy](https://share.streamlit.io/deploy) e entre com sua conta GitHub.

3. Preencha os campos:
   - **Repository**: `duarteleonardosales/xml-to-danfe`
   - **Branch**: `main`
   - **Main file path**: `app.py`

4. Clique em **Deploy!**.

O Streamlit Cloud instalará automaticamente os pacotes do `requirements.txt` e publicará seu app em uma URL gratuita `https://...streamlit.app`.
