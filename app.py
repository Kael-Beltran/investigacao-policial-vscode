import os
import re
import threading
import time
import unicodedata
from datetime import date
import calendar
import psycopg2
import psycopg2.extras
from create_pdf import criar_pdf, criar_pdf_caso, criar_pdf_investigador, criar_pdf_registro
from flask import Flask, flash, redirect, render_template, request, send_file, send_from_directory, url_for, session
from werkzeug.security import check_password_hash

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

app = Flask(__name__)


app.secret_key = os.getenv("SECRET_KEY")
if not app.secret_key:
    if os.getenv("VERCEL"):
        raise RuntimeError("Configure SECRET_KEY nas variáveis de ambiente da Vercel.")
    app.secret_key = "chave-apenas-para-desenvolvimento-local"

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.getenv("VERCEL"))
)

DATABASE_URL = os.getenv("DATABASE_URL")


def resumo(erro):
    linhas = str(erro).strip().splitlines()
    return linhas[0] if linhas else type(erro).__name__


# ---------------------------------------------------------------------------
# Pool de conexões
#
# Abrir uma conexão nova com o banco (TCP + TLS + login) custa de 100 a 500 ms,
# principalmente em bancos remotos como o Neon. Antes, cada consulta abria e
# fechava uma conexão: o painel fazia 5 e a página de um caso fazia 7.
# Agora as conexões ficam guardadas e são reaproveitadas entre as consultas
# (e entre requisições, enquanto a instância estiver "quente").
# ---------------------------------------------------------------------------
_MAX_OCIOSAS = 4          # quantas conexões guardar para reuso
_TESTAR_APOS = 20         # segundos parada: testa a conexão antes de reusar
_ociosas = []             # lista de (conexao, instante_do_ultimo_uso)
_trava_pool = threading.Lock()


def _abrir_conexao():
    return psycopg2.connect(
        DATABASE_URL,
        connect_timeout=10,
        keepalives=1,
        keepalives_idle=30,
        keepalives_interval=10,
        keepalives_count=3,
    )


def _conexao_viva(con, ultimo_uso):
    if con.closed:
        return False
    if time.monotonic() - ultimo_uso < _TESTAR_APOS:
        return True
    # Ficou parada um tempo: o servidor pode ter derrubado a conexão.
    try:
        con.autocommit = True
        with con.cursor() as cur:
            cur.execute("SELECT 1")
        return True
    except Exception:
        return False


def _pegar_do_pool():
    while True:
        with _trava_pool:
            if not _ociosas:
                return None
            con, ultimo_uso = _ociosas.pop()
        if _conexao_viva(con, ultimo_uso):
            return con
        try:
            con.close()
        except Exception:
            pass


def _devolver_ao_pool(con):
    try:
        if con.closed:
            return
        # Nunca devolve uma conexão com transação aberta ou em erro.
        if con.info.transaction_status != psycopg2.extensions.TRANSACTION_STATUS_IDLE:
            con.rollback()
        con.autocommit = False
        with _trava_pool:
            if len(_ociosas) < _MAX_OCIOSAS:
                _ociosas.append((con, time.monotonic()))
                return
    except Exception:
        pass
    try:
        con.close()
    except Exception:
        pass


class _ConexaoDoPool:
    """Funciona como uma conexão comum, mas close() devolve ao pool."""

    def __init__(self, con):
        self._con = con
        self._devolvida = False

    def __getattr__(self, nome):
        return getattr(self._con, nome)

    def close(self):
        if not self._devolvida:
            self._devolvida = True
            _devolver_ao_pool(self._con)


def obter_conexao():
    """Entrega uma conexão (do pool ou nova). Levanta exceção se falhar."""
    con = _pegar_do_pool() or _abrir_conexao()
    con.autocommit = False
    return _ConexaoDoPool(con)


def conectar():
    if not DATABASE_URL:
        flash("DATABASE_URL não foi encontrada.", "erro")
        return None
    try:
        return obter_conexao()
    except Exception as erro:
        print("Erro ao conectar ao banco:", erro)
        flash(f"Erro ao conectar ao banco de dados: {resumo(erro)}", "erro")
        return None

def validar_cpf(cpf):
    cpf = re.sub(r"\D", "", cpf or "")

    if len(cpf) != 11:
        return False

    if cpf == cpf[0] * 11:
        return False


    soma = sum(
        int(cpf[i]) * (10 - i)
        for i in range(9)
    )

    resto = (soma * 10) % 11
    digito1 = 0 if resto == 10 else resto

    if digito1 != int(cpf[9]):
        return False


    soma = sum(
        int(cpf[i]) * (11 - i)
        for i in range(10)
    )

    resto = (soma * 10) % 11
    digito2 = 0 if resto == 10 else resto

    if digito2 != int(cpf[10]):
        return False

    return True


def validar_data_nascimento(data_texto):
    try:
        nascimento = date.fromisoformat(data_texto)
    except (ValueError, TypeError):
        return False

    hoje = date.today()


    if nascimento > hoje:
        return False


    ano_limite = hoje.year - 120
    mes_limite = hoje.month
    dia_limite = min(
        hoje.day,
        calendar.monthrange(ano_limite, hoje.month)[1]
    )

    data_limite = date(ano_limite, mes_limite, dia_limite)

    if nascimento < data_limite:
        return False

    return True

def nome_arquivo(texto, padrao="arquivo"):
    """Transforma um titulo em nome de arquivo seguro (sem acentos ou simbolos)."""
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    texto = texto.encode("ascii", "ignore").decode("ascii")
    texto = re.sub(r"[^A-Za-z0-9]+", "_", texto).strip("_")[:60]
    return texto or padrao


def titulo_do_caso(caso_id):
    if not caso_id:
        return None
    caso = consultar("SELECT titulo FROM casos WHERE id = %s", (caso_id,))
    return caso[0]["titulo"] if caso else None


def consultar(sql, params=()):
    con = conectar()
    if not con:
        return []
    try:
        con.autocommit = True  # consulta simples: dispensa BEGIN/COMMIT
        with con.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    except Exception as erro:
        print("ERRO NA CONSULTA:", erro)
        flash(f"Erro ao consultar o banco de dados: {resumo(erro)}", "erro")
        return []
    finally:
        con.close()


def executar(sql, params=()):
    con = conectar()
    if not con:
        return False

    try:
        with con.cursor() as cur:
            cur.execute(sql, params)

        con.commit()
        return True

    except psycopg2.errors.ForeignKeyViolation:
        con.rollback()
        print("Erro: chave estrangeira inválida.")
        flash(
            "Não foi possível cadastrar! O caso informado não existe. Verifique o ID.",
            "erro"
        )
        return False

    except Exception as erro:
        con.rollback()
        print("Erro no banco:", erro)
        flash(
            f"Erro ao gravar no banco de dados: {resumo(erro)}",
            "erro"
        )
        return False

    finally:
        con.close()


def campo(nome):
    valor = (request.form.get(nome) or "").strip()
    return valor or None


def avisar(ok, texto):
    if ok:
        flash(texto, "ok")


def ids_investigadores_form():
    """Lê os investigadores marcados no formulário (campo "investigador_ids").

    Retorna uma lista de ids inteiros, sem repetição e na ordem recebida.
    Lista vazia é válida (caso sem equipe). Retorna None se algum valor for inválido.
    """
    ids = []
    for valor in request.form.getlist("investigador_ids"):
        valor = (valor or "").strip()
        if not re.fullmatch(r"[0-9]+", valor):
            return None
        numero = int(valor)
        if not 0 < numero <= 9223372036854775807:
            return None
        if numero not in ids:
            ids.append(numero)
    return ids


def salvar_vinculos_investigadores(con, caso_id, investigador_ids):
    """Substitui a equipe do caso pelos investigadores informados.

    Não faz commit nem rollback: quem chama controla a transação, assim o caso
    e a equipe são gravados juntos (ou nenhum dos dois).
    Levanta ValueError se algum investigador não existir.
    """
    with con.cursor() as cur:
        if investigador_ids:
            cur.execute(
                "SELECT id FROM investigadores WHERE id = ANY(%s)",
                (investigador_ids,)
            )
            existentes = {linha[0] for linha in cur.fetchall()}
            if existentes != set(investigador_ids):
                raise ValueError(
                    "Um ou mais investigadores selecionados não existem."
                )

        cur.execute(
            "DELETE FROM caso_investigadores WHERE caso_id = %s",
            (caso_id,)
        )
        for investigador_id in investigador_ids:
            cur.execute(
                """
                INSERT INTO caso_investigadores (caso_id, investigador_id)
                VALUES (%s, %s)
                ON CONFLICT DO NOTHING
                """,
                (caso_id, investigador_id)
            )


_equipe_pronta = False


def garantir_tabelas_equipe():
    """Cria a tabela da equipe (e as colunas usadas pelos investigadores) se faltarem.

    Roda uma vez por processo. Primeiro só LÊ o catálogo para ver se falta algo;
    os comandos ALTER/CREATE (que travam a tabela) só rodam quando necessário.
    """
    global _equipe_pronta
    if _equipe_pronta or not DATABASE_URL:
        return
    try:
        con = obter_conexao()
    except Exception as erro:
        print("Não foi possível preparar as tabelas da equipe:", erro)
        return
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT
                    to_regclass('public.caso_investigadores') IS NOT NULL,
                    (SELECT COUNT(*) FROM information_schema.columns
                      WHERE table_name = 'investigadores'
                        AND column_name IN ('matricula', 'telefone'))
                """
            )
            tabela_existe, colunas = cur.fetchone()

            if tabela_existe and colunas == 2:
                con.rollback()
                _equipe_pronta = True
                return

            cur.execute("ALTER TABLE investigadores ADD COLUMN IF NOT EXISTS matricula TEXT")
            cur.execute("ALTER TABLE investigadores ADD COLUMN IF NOT EXISTS telefone TEXT")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS caso_investigadores (
                    caso_id BIGINT NOT NULL REFERENCES casos(id) ON DELETE CASCADE,
                    investigador_id BIGINT NOT NULL REFERENCES investigadores(id) ON DELETE CASCADE,
                    PRIMARY KEY (caso_id, investigador_id)
                )
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_caso_investigadores_investigador_id
                ON caso_investigadores (investigador_id)
                """
            )
        con.commit()
        _equipe_pronta = True
    except Exception as erro:
        con.rollback()
        print("Não foi possível preparar as tabelas da equipe:", erro)
    finally:
        con.close()


def buscar_equipe(caso_id):
    """Investigadores que trabalham no caso, em ordem alfabética."""
    return consultar(
        """
        SELECT i.*
        FROM investigadores i
        JOIN caso_investigadores ci ON ci.investigador_id = i.id
        WHERE ci.caso_id = %s
        ORDER BY i.nome
        """,
        (caso_id,)
    )


app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 60 * 60 * 24 * 30


@app.url_defaults
def versionar_estaticos(endpoint, values):
    """Acrescenta ?v=<data do arquivo> nos CSS/JS: com cache longo, ao editar
    um arquivo o navegador baixa a versão nova automaticamente."""
    if endpoint == "static" and "filename" in values and "v" not in values:
        try:
            caminho = os.path.join(app.static_folder, values["filename"])
            values["v"] = int(os.path.getmtime(caminho))
        except OSError:
            pass

    if endpoint == "arquivos_js" and "nome" in values and "v" not in values:
        try:
            caminho = os.path.join(app.root_path, "js", values["nome"])
            values["v"] = int(os.path.getmtime(caminho))
        except OSError:
            pass


@app.after_request
def cache_dos_arquivos(resposta):
    """Deixa o navegador guardar CSS, JS e imagens (menos requisições a cada página)."""
    if request.endpoint in ("static", "arquivos_js") and resposta.status_code == 200:
        resposta.headers["Cache-Control"] = "public, max-age=2592000"
    return resposta


@app.before_request
def proteger_paginas():
    paginas_publicas = {"home", "login", "arquivos_js", "static"}

    if request.endpoint is None or request.endpoint in paginas_publicas:
        return

    if "usuario_id" not in session:
        flash("Faça login para acessar essa página.", "erro")
        return redirect(url_for("login"))

    garantir_tabelas_equipe()


@app.route("/login", methods=["GET", "POST"])
def login():
    if "usuario_id" in session:
        return redirect(url_for("pagina_casos"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        senha = request.form.get("senha") or ""

        if not email or not senha:
            flash("Informe o e-mail e a senha.", "erro")
            return redirect(url_for("login"))

        usuarios = consultar(
            """
            SELECT id, nome, email, senha_hash
            FROM usuarios
            WHERE LOWER(email) = %s
            """,
            (email,)
        )

        if not usuarios:
            flash("E-mail ou senha incorretos.", "erro")
            return redirect(url_for("login"))

        usuario = usuarios[0]

        if not check_password_hash(usuario["senha_hash"], senha):
            flash("E-mail ou senha incorretos.", "erro")
            return redirect(url_for("login"))

        session.clear()
        session["usuario_id"] = usuario["id"]
        session["usuario_nome"] = usuario["nome"]

        flash("Login realizado com sucesso!", "ok")
        return redirect(url_for("pagina_casos"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Você saiu da sua conta.", "ok")
    return redirect(url_for("home"))


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/painel")
def painel():
    totais = consultar(
        """
        SELECT
            (SELECT COUNT(*) FROM casos) AS casos,
            (SELECT COUNT(*) FROM evidencias) AS evidencias,
            (SELECT COUNT(*) FROM suspeitos) AS suspeitos,
            (SELECT COUNT(*) FROM testemunhas) AS testemunhas
        """
    )
    return render_template(
        "painel.html",
        totais=totais[0] if totais else None,
        ultimos_casos=consultar("SELECT * FROM casos ORDER BY id DESC LIMIT 5"),
        ultimas_evidencias=consultar("SELECT * FROM evidencias ORDER BY id DESC LIMIT 5"),
        ultimos_suspeitos=consultar("SELECT * FROM suspeitos ORDER BY id DESC LIMIT 5"),
        ultimas_testemunhas=consultar("SELECT * FROM testemunhas ORDER BY id DESC LIMIT 5")
    )


@app.route("/casos")
def pagina_casos():
    return render_template(
        "mostrar_casos.html",
        casos=consultar("SELECT * FROM casos ORDER BY id")
    )


@app.route("/caso/<int:caso_id>")
def detalhes_caso(caso_id):
    caso = consultar(
        "SELECT * FROM casos WHERE id = %s",
        (caso_id,)
    )

    if not caso:
        return "Caso não encontrado", 404

    equipe = buscar_equipe(caso_id)
    investigadores_vinculados_ids = [item["id"] for item in equipe]

    return render_template(
        "detalhes_caso.html",
        caso=caso[0],
        suspeitos=consultar(
            "SELECT * FROM suspeitos WHERE caso_id = %s",
            (caso_id,)
        ),
        evidencias=consultar(
            "SELECT * FROM evidencias WHERE caso_id = %s",
            (caso_id,)
        ),
        testemunhas=consultar(
            "SELECT * FROM testemunhas WHERE caso_id = %s",
            (caso_id,)
        ),
        investigadores=consultar(
            "SELECT * FROM investigadores ORDER BY nome"
        ),
        investigadores_vinculados_ids=investigadores_vinculados_ids,
        equipe=equipe
    )

@app.route("/investigador/<int:investigador_id>")
def detalhes_investigador(investigador_id):
    investigador = consultar(
        "SELECT * FROM investigadores WHERE id = %s",
        (investigador_id,)
    )
    if not investigador:
        return "Investigador não encontrado", 404

    casos = consultar(
        """
        SELECT c.*
        FROM casos c
        JOIN caso_investigadores ci ON ci.caso_id = c.id
        WHERE ci.investigador_id = %s
        ORDER BY c.id
        """,
        (investigador_id,)
    )
    return render_template(
        "detalhes_investigador.html",
        investigador=investigador[0],
        casos=casos
    )


@app.route("/caso/<int:caso_id>/equipe", methods=["POST"])
def salvar_equipe_caso(caso_id):
    investigador_ids = ids_investigadores_form()
    if investigador_ids is None:
        flash("A seleção de investigadores é inválida.", "erro")
        return redirect(url_for("detalhes_caso", caso_id=caso_id))

    con = conectar()
    if not con:
        return redirect(url_for("detalhes_caso", caso_id=caso_id))

    try:
        with con.cursor() as cur:
            cur.execute("SELECT id FROM casos WHERE id = %s", (caso_id,))
            if not cur.fetchone():
                con.rollback()
                return "Caso não encontrado", 404

        salvar_vinculos_investigadores(con, caso_id, investigador_ids)
        con.commit()


        with con.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM caso_investigadores WHERE caso_id = %s",
                (caso_id,)
            )
            gravados = cur.fetchone()[0]

        if gravados != len(investigador_ids):
            flash("A equipe foi enviada, mas não foi possível confirmar a gravação.", "erro")
        elif gravados == 0:
            flash("Equipe removida: o caso está sem investigadores.", "ok")
        elif gravados == 1:
            flash("Equipe salva: 1 investigador no caso.", "ok")
        else:
            flash(f"Equipe salva: {gravados} investigadores no caso.", "ok")
    except ValueError as erro:
        con.rollback()
        flash(str(erro), "erro")
    except Exception as erro:
        con.rollback()
        print("Erro ao atualizar equipe do caso:", erro)
        flash(f"Erro ao atualizar a equipe: {resumo(erro)}", "erro")
    finally:
        con.close()

    return redirect(url_for("detalhes_caso", caso_id=caso_id))


@app.route("/investigadores")
def pagina_investigadores():
    return render_template(
        "mostrar_investigadores.html",
        investigadores=consultar("SELECT * FROM investigadores ORDER BY id")
    )


@app.route("/suspeitos")
def pagina_suspeitos():
    return render_template(
        "mostrar_suspeitos.html",
        suspeitos=consultar("SELECT * FROM suspeitos ORDER BY id")
    )


@app.route("/adicionar-informacoes")
def pagina_adicionar_informacoes():
    return render_template("adicionar_informacoes.html")


@app.route("/registrar-caso")
def pagina_registrar_caso():
    return render_template(
        "registrar_caso.html",
        investigadores=consultar("SELECT * FROM investigadores ORDER BY nome")
    )


@app.route("/novo-suspeito")
def pagina_novo_suspeito():
    return render_template("cadastrar_suspeito.html")


@app.route("/nova-evidencia")
def pagina_nova_evidencia():
    return render_template("adicionar_evidencia.html")


@app.route("/nova-testemunha")
def pagina_nova_testemunha():
    return render_template("cadastrar_testemunha.html")


@app.route("/salvar-caso", methods=["POST"])
def salvar_caso():
    investigador_ids = ids_investigadores_form()
    if investigador_ids is None:
        flash("A seleção de investigadores é inválida.", "erro")
        return redirect(url_for("pagina_registrar_caso"))

    con = conectar()
    if not con:
        return redirect(url_for("pagina_registrar_caso"))

    try:
        with con.cursor() as cur:
            cur.execute(
                """
                INSERT INTO casos (titulo, tipo_crime, descricao)
                VALUES (%s, %s, %s)
                RETURNING id
                """,
                (campo("titulo"), campo("tipo"), campo("descricao"))
            )
            caso_id = cur.fetchone()[0]
        salvar_vinculos_investigadores(con, caso_id, investigador_ids)
        con.commit()
        flash("Caso registrado com sucesso.", "ok")
    except ValueError as erro:
        con.rollback()
        flash(str(erro), "erro")
    except Exception as erro:
        con.rollback()
        print("Erro ao registrar caso:", erro)
        flash(f"Erro ao gravar no banco de dados: {resumo(erro)}", "erro")
    finally:
        con.close()

    return redirect(url_for("pagina_casos"))


@app.route("/salvar-suspeito", methods=["POST"])
def salvar_suspeito():

    nome = campo("nome")
    cpf = campo("cpf")
    nascimento = campo("nascimento")
    endereco = campo("endereco")
    caso_id = campo("caso_id")


    if not validar_cpf(cpf):
        flash("CPF inválido! Digite um CPF com dígitos verificadores válidos.", "erro")
        return redirect(url_for("pagina_novo_suspeito"))


    if not validar_data_nascimento(nascimento):
        flash(
            "Data de nascimento inválida! Informe uma data entre hoje e 120 anos atrás.",
            "erro"
        )
        return redirect(url_for("pagina_novo_suspeito"))


    ok = executar(
        """
        INSERT INTO suspeitos
        (nome, cpf, data_nascimento, endereco, caso_id)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (
            nome,
            re.sub(r"\D", "", cpf),
            nascimento,
            endereco,
            caso_id
        )
    )

    avisar(ok, "Suspeito cadastrado com sucesso.")

    if ok:
        return redirect(url_for("pagina_suspeitos"))

    return redirect(url_for("pagina_novo_suspeito"))


@app.route("/salvar-evidencia", methods=["POST"])
def salvar_evidencia():
    tipo = campo("tipo")
    if tipo == "Outro":
        especificado = campo("tipo_outro")
        if not especificado:
            flash("Especifique o tipo da evidência.", "erro")
            return redirect(url_for("pagina_nova_evidencia"))
        tipo = f"Outro: {especificado[:100]}"

    ok = executar(
        "INSERT INTO evidencias (descricao, tipo, local_encontrada, data_coleta, caso_id) VALUES (%s, %s, %s, %s, %s)",
        (
            campo("descricao"),
            tipo,
            campo("local_encontrada"),
            campo("data_coleta"),
            campo("caso_id")
        )
    )
    avisar(ok, "Evidência adicionada com sucesso.")
    return redirect(url_for("pagina_adicionar_informacoes"))


@app.route("/salvar-testemunha", methods=["POST"])
def salvar_testemunha():
    ok = executar(
        "INSERT INTO testemunhas (nome, telefone, endereco, depoimento, caso_id) VALUES (%s, %s, %s, %s, %s)",
        (
            campo("nome"),
            campo("telefone"),
            campo("endereco"),
            campo("depoimento"),
            campo("caso_id")
        )
    )
    avisar(ok, "Testemunha cadastrada com sucesso.")
    return redirect(url_for("pagina_adicionar_informacoes"))


@app.route("/exportar-pdf-caso/<int:caso_id>")
def exportar_pdf_caso(caso_id):
    caso = consultar(
        "SELECT * FROM casos WHERE id = %s",
        (caso_id,)
    )

    if not caso:
        return "Caso não encontrado", 404

    caso = caso[0]

    suspeitos = consultar(
        "SELECT * FROM suspeitos WHERE caso_id = %s",
        (caso_id,)
    )

    evidencias = consultar(
        "SELECT * FROM evidencias WHERE caso_id = %s",
        (caso_id,)
    )

    testemunhas = consultar(
        "SELECT * FROM testemunhas WHERE caso_id = %s",
        (caso_id,)
    )

    arquivo = criar_pdf_caso(
        caso,
        suspeitos,
        evidencias,
        testemunhas,
        equipe=buscar_equipe(caso_id)
    )

    return send_file(
        arquivo,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{nome_arquivo(caso['titulo'], f'caso_{caso_id}')}.pdf"
    )


@app.route("/exportar-pdf-investigador/<int:investigador_id>")
def exportar_pdf_investigador(investigador_id):
    investigador = consultar(
        "SELECT * FROM investigadores WHERE id = %s",
        (investigador_id,)
    )
    if not investigador:
        return "Investigador não encontrado", 404

    casos = consultar(
        """
        SELECT c.*
        FROM casos c
        JOIN caso_investigadores ci ON ci.caso_id = c.id
        WHERE ci.investigador_id = %s
        ORDER BY c.id
        """,
        (investigador_id,)
    )
    arquivo = criar_pdf_investigador(investigador[0], casos)
    return send_file(
        arquivo,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"investigador_{nome_arquivo(investigador[0]['nome'], str(investigador_id))}.pdf"
    )


@app.route("/exportar-pdf-suspeitos")
def exportar_pdf_suspeitos():
    caso_id = request.args.get("caso_id", type=int)
    if caso_id:
        dados = consultar("SELECT * FROM suspeitos WHERE caso_id = %s ORDER BY id", (caso_id,))
    else:
        dados = consultar("SELECT * FROM suspeitos ORDER BY id")
    arquivo = criar_pdf_registro(
        f"Suspeitos do Caso #{caso_id}" if caso_id else "Relatorio de Suspeitos",
        dados,
        [("ID", "id"), ("Nome", "nome"), ("CPF", "cpf"),
         ("Data de nascimento", "data_nascimento"), ("Endereco", "endereco"),
         ("Caso ID", "caso_id")]
    )
    return send_file(arquivo, mimetype="application/pdf", as_attachment=True,
                     download_name=(f"suspeitos_{nome_arquivo(titulo_do_caso(caso_id), f'caso_{caso_id}')}.pdf" if caso_id else "relatorio_suspeitos.pdf"))


@app.route("/exportar-pdf-suspeito/<int:registro_id>")
def exportar_pdf_suspeito(registro_id):
    dados = consultar("SELECT * FROM suspeitos WHERE id = %s", (registro_id,))
    if not dados:
        return "Suspeito nao encontrado", 404
    arquivo = criar_pdf_registro("Ficha do Suspeito", dados,
        [("ID", "id"), ("Nome", "nome"), ("CPF", "cpf"),
         ("Data de nascimento", "data_nascimento"), ("Endereco", "endereco"),
         ("Caso ID", "caso_id")])
    return send_file(arquivo, mimetype="application/pdf", as_attachment=True,
                     download_name=f"suspeito_{registro_id}.pdf")


@app.route("/exportar-pdf-casos")
def exportar_pdf_casos():
    dados = consultar("SELECT * FROM casos ORDER BY id")
    arquivo = criar_pdf_registro("Relatorio de Casos", dados,
        [("ID", "id"), ("Titulo", "titulo"), ("Tipo de crime", "tipo_crime"),
         ("Descricao", "descricao")])
    return send_file(arquivo, mimetype="application/pdf", as_attachment=True,
                     download_name="relatorio_casos.pdf")


@app.route("/exportar-pdf-investigadores")
def exportar_pdf_investigadores():
    dados = consultar("SELECT * FROM investigadores ORDER BY id")
    arquivo = criar_pdf_registro("Relatorio de Investigadores", dados,
        [("ID", "id"), ("Nome", "nome"), ("Matricula", "matricula"),
         ("Cargo", "cargo"), ("Telefone", "telefone"), ("Email", "email")])
    return send_file(arquivo, mimetype="application/pdf", as_attachment=True,
                     download_name="relatorio_investigadores.pdf")


@app.route("/exportar-pdf-evidencias")
def exportar_pdf_evidencias():
    caso_id = request.args.get("caso_id", type=int)
    if caso_id:
        dados = consultar("SELECT * FROM evidencias WHERE caso_id = %s ORDER BY id", (caso_id,))
    else:
        dados = consultar("SELECT * FROM evidencias ORDER BY id")
    arquivo = criar_pdf_registro(
        f"Evidencias do Caso #{caso_id}" if caso_id else "Relatorio de Evidencias", dados,
        [("ID", "id"), ("Descricao", "descricao"), ("Tipo", "tipo"),
         ("Local encontrada", "local_encontrada"), ("Data da coleta", "data_coleta"),
         ("Caso ID", "caso_id")])
    return send_file(arquivo, mimetype="application/pdf", as_attachment=True,
                     download_name=(f"evidencias_{nome_arquivo(titulo_do_caso(caso_id), f'caso_{caso_id}')}.pdf" if caso_id else "relatorio_evidencias.pdf"))


@app.route("/exportar-pdf-testemunhas")
def exportar_pdf_testemunhas():
    caso_id = request.args.get("caso_id", type=int)
    if caso_id:
        dados = consultar("SELECT * FROM testemunhas WHERE caso_id = %s ORDER BY id", (caso_id,))
    else:
        dados = consultar("SELECT * FROM testemunhas ORDER BY id")
    arquivo = criar_pdf_registro(
        f"Testemunhas do Caso #{caso_id}" if caso_id else "Relatorio de Testemunhas", dados,
        [("ID", "id"), ("Nome", "nome"), ("Telefone", "telefone"),
         ("Endereco", "endereco"), ("Depoimento", "depoimento"),
         ("Caso ID", "caso_id")])
    return send_file(arquivo, mimetype="application/pdf", as_attachment=True,
                     download_name=(f"testemunhas_{nome_arquivo(titulo_do_caso(caso_id), f'caso_{caso_id}')}.pdf" if caso_id else "relatorio_testemunhas.pdf"))


@app.route("/exportar-pdf-evidencia/<int:registro_id>")
def exportar_pdf_evidencia(registro_id):
    dados = consultar("SELECT * FROM evidencias WHERE id = %s", (registro_id,))
    if not dados:
        return "Evidencia nao encontrada", 404
    arquivo = criar_pdf_registro("Ficha da Evidencia", dados,
        [("ID", "id"), ("Descricao", "descricao"), ("Tipo", "tipo"),
         ("Local encontrada", "local_encontrada"), ("Data da coleta", "data_coleta"),
         ("Caso ID", "caso_id")])
    return send_file(arquivo, mimetype="application/pdf", as_attachment=True,
                     download_name=f"evidencia_{registro_id}.pdf")


@app.route("/exportar-pdf-testemunha/<int:registro_id>")
def exportar_pdf_testemunha(registro_id):
    dados = consultar("SELECT * FROM testemunhas WHERE id = %s", (registro_id,))
    if not dados:
        return "Testemunha nao encontrada", 404
    arquivo = criar_pdf_registro("Ficha da Testemunha", dados,
        [("ID", "id"), ("Nome", "nome"), ("Telefone", "telefone"),
         ("Endereco", "endereco"), ("Depoimento", "depoimento"),
         ("Caso ID", "caso_id")])
    return send_file(arquivo, mimetype="application/pdf", as_attachment=True,
                     download_name=f"testemunha_{registro_id}.pdf")


@app.route("/js/<path:nome>")
def arquivos_js(nome):
    return send_from_directory(
        os.path.join(app.root_path, "js"),
        nome
    )


@app.route("/novo-investigador")
def pagina_novo_investigador():
    return render_template("cadastrar_investigador.html")


@app.route("/salvar-investigador", methods=["POST"])
def salvar_investigador():
    nome = campo("nome")
    matricula = campo("matricula")
    cargo = campo("cargo")
    telefone = campo("telefone")
    email = campo("email")

    if not all([nome, matricula, cargo, telefone, email]):
        flash("Preencha todos os campos obrigatórios.", "erro")
        return redirect(url_for("pagina_novo_investigador"))

    ok = executar(
        """
        INSERT INTO investigadores
        (nome, matricula, cargo, telefone, email)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (nome, matricula, cargo, telefone, email)
    )

    avisar(ok, "Investigador cadastrado com sucesso.")

    if ok:
        return redirect(url_for("pagina_investigadores"))

    return redirect(url_for("pagina_novo_investigador"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)