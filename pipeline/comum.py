"""Funcoes compartilhadas pelas etapas do pipeline (somente biblioteca padrao)."""
import json
import re
import sqlite3
import unicodedata
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DB_PATH = RAIZ / "db" / "leads.db"
SCHEMA_PATH = RAIZ / "db" / "schema.sql"


def conectar(db_path=DB_PATH):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return con


def carregar_json(caminho):
    return json.loads(Path(caminho).read_text(encoding="utf-8"))


def normalizar_texto(s):
    """minusculas, sem acento, sem pontuacao, espacos simples."""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return " ".join(s.split())


def normalizar_telefone(tel):
    """'+55 48 99120-1280' -> ('+5548991201280', 'celular'). Retorna (None, None) se vazio/invalido."""
    digitos = re.sub(r"\D", "", tel or "")
    if not digitos:
        return None, None
    if digitos.startswith("55") and len(digitos) in (12, 13):
        digitos = digitos[2:]
    if len(digitos) not in (10, 11):
        return None, None
    numero = digitos[2:]
    if len(numero) == 9 and numero[0] == "9":
        tipo = "celular"
    elif len(numero) == 8 and numero[0] in "2345":
        tipo = "fixo"
    else:
        tipo = "a verificar"
    return "+55" + digitos, tipo


def cnpj_digitos_validos(cnpj):
    """Checa os digitos verificadores do CNPJ (offline). Nao diz se a empresa existe/esta ativa."""
    d = re.sub(r"\D", "", cnpj or "")
    if len(d) != 14 or d == d[0] * 14:
        return False

    def dv(base, pesos):
        r = sum(int(x) * p for x, p in zip(base, pesos)) % 11
        return "0" if r < 2 else str(11 - r)

    p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    p2 = [6] + p1
    return d[12] == dv(d[:12], p1) and d[13] == dv(d[:12] + d[12], p2)


def mudar_status(con, lead_id, novo, etapa, motivo=None):
    atual = con.execute("SELECT status FROM leads WHERE id=?", (lead_id,)).fetchone()["status"]
    if atual == novo:
        return
    con.execute(
        "UPDATE leads SET status=?, motivo_descarte=CASE WHEN ?='descartado' THEN ? ELSE motivo_descarte END,"
        " atualizado_em=datetime('now') WHERE id=?",
        (novo, novo, motivo, lead_id),
    )
    con.execute(
        "INSERT INTO historico_status (lead_id, de_status, para_status, etapa, motivo) VALUES (?,?,?,?,?)",
        (lead_id, atual, novo, etapa, motivo),
    )


def bloqueado_por_opt_out(con, telefone=None, cnpj=None, nome_cidade=None, instagram=None):
    checks = [("telefone", telefone), ("cnpj", cnpj), ("nome_cidade", nome_cidade), ("instagram", instagram)]
    for tipo, valor in checks:
        if valor and con.execute("SELECT 1 FROM opt_out WHERE tipo=? AND valor=?", (tipo, valor)).fetchone():
            return True
    return False
