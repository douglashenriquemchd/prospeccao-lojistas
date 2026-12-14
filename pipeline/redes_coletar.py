"""Etapa 3 (coleta de evidencias): acha o Instagram de cada loja e guarda bio, site e posts.

Uso: python3 pipeline/redes_coletar.py <entrada.json> <saida.json>
  entrada: lista de {"cnpj", "nome", "cidade", "bairro", "handles": [opcional, @ ja conhecidos]}

Como funciona:
- Usa so a API oficial (Business Discovery) pela conta comercial da annakock. O token e
  injetado pela rede do ambiente (nao fica em codigo nem em variavel).
- Testa @ conhecidos primeiro e depois variacoes do nome (moonlightpijamas, moonlight.pijamas,
  moonlightpijamasfloripa...). Para no primeiro perfil cuja cidade bate.
- Pausa entre chamadas e para sozinho se o uso da API passar do limite configurado.
- So coleta evidencias. A conclusao (vende pijama? multimarca? nota) e feita depois, com revisao.
"""
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from marcas_citadas import detectar as marcas_citadas

IG_ID = "17841402117354325"           # @annakocksleepwear (conta que faz a consulta)
API = "https://graph.facebook.com/v27.0"
PAUSA_S = 3
USO_MAX = 60                           # % do limite da Meta: acima disso, para
MAX_VARIACOES = 8
CAMPOS = ("username,name,biography,website,followers_count,media_count,"
          "media.limit(12){caption,timestamp,permalink,media_type}")
GENERICAS = {"ltda", "me", "epp", "eireli", "comercio", "de", "e", "da", "do"}
SINAIS_CIDADE = {
    "florianopolis": ["floripa", "florianopolis", "florianópolis", "fpolis", "fln", "ilha da magia",
                      "(48)", "48 9", "+55 48", "5548"],
}


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return [w for w in re.sub(r"[^a-z0-9]+", " ", s).split() if w not in GENERICAS]


def variacoes(nome, cidade):
    w = norm(nome)
    if not w:
        return []
    base = ["".join(w), ".".join(w), "_".join(w)]
    sufixos = ["", "floripa", "fpolis", "oficial", "sc", "store"]
    out = []
    for b in base:
        for s in sufixos:
            for sep in ([""] if not s else ["", "_", "."]):
                h = f"{b}{sep}{s}"
                if 3 <= len(h) <= 30 and h not in out:
                    out.append(h)
    # ordem: juntos sem sufixo, depois com cidade, depois o resto
    out.sort(key=lambda h: (0 if h == base[0] else 1 if "floripa" in h or "fpolis" in h else 2, len(h)))
    return out[:MAX_VARIACOES]


ultimo_uso = 0
CODIGOS_LIMITE = {4, 17, 32, 613, 80002}


class LimiteAPI(Exception):
    """A Meta recusou por limite de uso: nao e 'perfil nao encontrado'."""


def consultar(handle):
    global ultimo_uso
    q = f"business_discovery.username({handle}){{{CAMPOS}}}"
    url = f"{API}/{IG_ID}?fields={urllib.parse.quote(q, safe='(){},.')}"
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            uso = r.headers.get("X-Business-Use-Case-Usage") or "{}"
            corpo = json.loads(r.read())
    except urllib.error.HTTPError as e:
        uso = e.headers.get("X-Business-Use-Case-Usage") or "{}"
        corpo = json.loads(e.read() or b"{}")
    try:
        ultimo_uso = max(max(i.get("call_count", 0), i.get("total_time", 0), i.get("total_cputime", 0))
                         for lst in json.loads(uso).values() for i in lst)
    except (ValueError, AttributeError):
        pass
    if "error" in corpo:
        err = corpo["error"]
        if err.get("code") in CODIGOS_LIMITE or "limit" in (err.get("message") or "").lower():
            raise LimiteAPI(err.get("message", ""))
        return None, err.get("message", "")
    return corpo.get("business_discovery"), None


def cidade_bate(perfil, cidade, bairro):
    texto = " ".join([perfil.get("biography") or "", perfil.get("website") or ""] +
                     [m.get("caption") or "" for m in perfil.get("media", {}).get("data", [])]).lower()
    achados = [s for s in SINAIS_CIDADE.get(cidade, [cidade]) if s in texto]
    if bairro and bairro.lower() in texto:
        achados.append(bairro.lower())
    return achados


def main(entrada, saida):
    global ultimo_uso
    lojas = json.load(open(entrada, encoding="utf-8"))
    resultados = []
    for loja in lojas:
        tentativas, achado = [], None
        for h in loja.get("handles", []) + [v for v in variacoes(loja["nome"], loja["cidade"])
                                             if v not in loja.get("handles", [])]:
            if ultimo_uso >= USO_MAX:
                print(f"PARADO: uso da API em {ultimo_uso}% (limite {USO_MAX}%)", file=sys.stderr)
                break
            try:
                perfil, erro = consultar(h.lstrip("@"))
            except LimiteAPI as e:
                print(f"PARADO: limite da API da Meta ({e}). Rode de novo mais tarde.", file=sys.stderr)
                ultimo_uso = 100
                tentativas.append({"handle": h, "resultado": "nao consultado: limite da API"})
                break
            time.sleep(PAUSA_S)
            if not perfil:
                tentativas.append({"handle": h, "resultado": "nao encontrado/nao comercial"})
                continue
            sinais = cidade_bate(perfil, loja["cidade"], loja.get("bairro"))
            tentativas.append({"handle": h, "resultado": "encontrado", "sinais_cidade": sinais})
            if sinais:
                achado = {**perfil, "sinais_cidade": sinais}
                break
            if achado is None:
                achado = {**perfil, "sinais_cidade": [], "alerta": "cidade nao confirmada"}
        resultados.append({**loja, "instagram": achado, "tentativas": tentativas,
                           "marcas_citadas": marcas_citadas(achado),
                           "fonte": "Instagram Graph API - Business Discovery"})
        st = (achado or {}).get("username", "-")
        print(f"{loja['nome'][:30]:30} -> @{st}  ({len(tentativas)} tentativas, uso {ultimo_uso}%)")
        if ultimo_uso >= USO_MAX:
            break
    json.dump(resultados, open(saida, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
