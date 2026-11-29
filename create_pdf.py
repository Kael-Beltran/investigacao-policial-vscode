from fpdf import FPDF
from io import BytesIO

_SUBSTITUICOES = {
    "\u2013": "-", "\u2014": "-", "\u2018": "'", "\u2019": "'",
    "\u201c": '"', "\u201d": '"', "\u2026": "...", "\u2022": "-",
    "\u00a0": " ", "\u2192": "->", "\u2713": "v",
}


def texto_seguro(valor, vazio="Nao informado"):
    """Converte para um texto que a fonte padrao do PDF (latin-1) aceita."""
    if valor is None or str(valor).strip() == "":
        texto = vazio
    else:
        texto = str(valor)
    for origem, destino in _SUBSTITUICOES.items():
        texto = texto.replace(origem, destino)
    return texto.encode("latin-1", "replace").decode("latin-1")


def _paragrafo(pdf, texto, altura=8, borda=0):
    """multi_cell que sempre volta para a margem esquerda (evita erro de largura zero)."""
    pdf.multi_cell(
        w=0,
        h=altura,
        text=texto_seguro(texto),
        border=borda,
        new_x="LMARGIN",
        new_y="NEXT",
    )


def _titulo_secao(pdf, texto):
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(w=0, h=10, text=texto_seguro(texto), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=11)


def _lista_ou_vazio(pdf, itens, campo, vazio):
    if itens:
        for item in itens:
            _paragrafo(pdf, item.get(campo), borda=1)
    else:
        _paragrafo(pdf, vazio, borda=1)


def criar_pdf(nomes):
    pdf = FPDF(
        orientation="P",
        unit="mm",
        format="A4",
    )
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(
        w=0,
        h=15,
        text="Relatorio de Nomes",
        align="C",
        new_x="LMARGIN",
        new_y="NEXT",
    )

    pdf.ln(5)

    pdf.set_font("Helvetica", size=12)
    pdf.cell(
        w=0,
        h=10,
        text=f"Quantidade de registros: {len(nomes)}",
        new_x="LMARGIN",
        new_y="NEXT",
    )

    pdf.ln(5)

    pdf.set_font("Helvetica", "B", 12)
    pdf.set_fill_color(220, 230, 241)

    pdf.cell(w=20, h=10, text="ID", border=1, align="C", fill=True)
    pdf.cell(
        w=0,
        h=10,
        text="Nome",
        border=1,
        align="C",
        fill=True,
        new_x="LMARGIN",
        new_y="NEXT",
    )

    pdf.set_font("Helvetica", size=11)

    for indice, nome in enumerate(nomes, start=1):
        pdf.cell(w=20, h=9, text=str(indice), border=1, align="C")
        pdf.cell(
            w=0,
            h=9,
            text=nome,
            border=1,
            new_x="LMARGIN",
            new_y="NEXT",
        )

    return BytesIO(pdf.output())


def criar_pdf_caso(caso, suspeitos, evidencias, testemunhas, equipe=None):
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(w=0, h=12, text=f"Caso #{caso['id']}", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "B", 18)
    _paragrafo(pdf, caso.get("titulo") or "Sem titulo", altura=10)

    pdf.ln(5)

    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(w=0, h=8, text="Tipo de crime:", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=11)
    _paragrafo(pdf, caso.get("tipo_crime"))

    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(w=0, h=8, text="Descricao:", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=11)
    _paragrafo(pdf, caso.get("descricao"))

    pdf.ln(8)

    _titulo_secao(pdf, "00. Equipe do caso")
    if equipe:
        for investigador in equipe:
            linha = investigador.get("nome") or "Nao informado"
            if investigador.get("cargo"):
                linha += f" - {investigador['cargo']}"
            _paragrafo(pdf, linha, borda=1)
    else:
        _paragrafo(pdf, "Nenhum investigador vinculado.", borda=1)

    pdf.ln(6)
    _titulo_secao(pdf, "01. Suspeitos")
    _lista_ou_vazio(pdf, suspeitos, "nome", "Nenhum suspeito registrado.")

    pdf.ln(6)
    _titulo_secao(pdf, "02. Evidencias")
    _lista_ou_vazio(pdf, evidencias, "descricao", "Nenhuma evidencia registrada.")

    pdf.ln(6)
    _titulo_secao(pdf, "03. Testemunhas")
    _lista_ou_vazio(pdf, testemunhas, "nome", "Nenhuma testemunha registrada.")

    return BytesIO(pdf.output())


def criar_pdf_investigador(investigador, casos):
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(w=0, h=12, text="Relatorio do Investigador", align="C",
             new_x="LMARGIN", new_y="NEXT")

    pdf.ln(5)
    pdf.set_font("Helvetica", "B", 12)
    _paragrafo(pdf, investigador.get("nome") or "Sem nome", altura=8)

    pdf.set_font("Helvetica", size=11)
    _paragrafo(pdf, f"Matricula: {texto_seguro(investigador.get('matricula'))}", altura=7)
    _paragrafo(pdf, f"Cargo: {texto_seguro(investigador.get('cargo'))}", altura=7)
    _paragrafo(pdf, f"Telefone: {texto_seguro(investigador.get('telefone'))}", altura=7)
    _paragrafo(pdf, f"Email: {texto_seguro(investigador.get('email'))}", altura=7)
    pdf.ln(5)

    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(w=0, h=10, text=f"Casos trabalhados: {len(casos)}",
             new_x="LMARGIN", new_y="NEXT")

    if casos:
        for caso in casos:
            pdf.set_font("Helvetica", "B", 11)
            _paragrafo(pdf, f"Caso #{caso['id']} - {texto_seguro(caso.get('titulo'), 'Sem titulo')}")
            pdf.set_font("Helvetica", size=10)
            _paragrafo(pdf, f"Tipo de crime: {texto_seguro(caso.get('tipo_crime'))}", altura=7)
            _paragrafo(pdf, f"Descricao: {texto_seguro(caso.get('descricao'), 'Nao informada')}", altura=7)
            pdf.ln(3)
    else:
        pdf.set_font("Helvetica", size=11)
        _paragrafo(pdf, "Nenhum caso vinculado a este investigador.")

    return BytesIO(pdf.output())


def criar_pdf_registro(titulo, registros, campos):
    """Gera um PDF simples com os campos informados de um ou mais registros."""
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 18)
    pdf.multi_cell(0, 11, texto_seguro(titulo), align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", size=11)
    pdf.cell(0, 8, f"Quantidade de registros: {len(registros)}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    if not registros:
        pdf.multi_cell(0, 8, "Nenhum registro encontrado.", new_x="LMARGIN", new_y="NEXT")
    else:
        for indice, registro in enumerate(registros, start=1):
            if pdf.get_y() > 255:
                pdf.add_page()
            pdf.set_font("Helvetica", "B", 13)
            pdf.multi_cell(0, 9, f"Registro {indice}", border=1, new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Helvetica", size=10)
            for rotulo, chave in campos:
                valor = texto_seguro(registro.get(chave))
                pdf.multi_cell(0, 7, f"{rotulo}: {valor}", border="LR", new_x="LMARGIN", new_y="NEXT")
            pdf.cell(0, 2, "", border="B", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(4)

    return BytesIO(pdf.output())
