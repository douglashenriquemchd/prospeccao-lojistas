"""Funcoes compartilhadas pelas etapas do pipeline (somente biblioteca padrao)."""
import json
import re
import unicodedata
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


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
    if len(numero) == 8 and numero[0] in "6789":
        # celular no formato antigo do WhatsApp (wa.me sem o 9): 48 9120-1280 -> 48 99120-1280
        digitos, numero = digitos[:2] + "9" + numero, "9" + numero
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
