"""Etapa 3 (coleta de evidencias): acha o Instagram de cada loja e guarda bio, site e posts.

Uso: python3 pipeline/redes_coletar.py <entrada.json> <saida.json>
  entrada: lista de {"cnpj", "nome", "cidade", "bairro", "handles": [opcional, @ ja conhecidos]}

Como funciona:
- Usa so a API oficial (Business Discovery) pela conta comercial da annakock. O token e
  injetado pela rede do ambiente (nao fica em codigo nem em variavel).
- Testa @ conhecidos primeiro e depois variacoes do nome (moonlightpijamas, moonlight.pijamas,
  moonlightpijamasfloripa...). Para no primeiro perfil cuja cidade bate.
- Toda chamada passa por pipeline/meta_api.py (orcamento, pausas, bloqueio apos aviso da Meta).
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
from meta_api import business_discovery, LimiteAPI, CFG as META_CFG

MAX_VARIACOES = META_CFG["max_tentativas_de_arroba_por_loja"]   # pausas e limites ficam no meta_api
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


def cidade_bate(perfil, cidade, bairro):
    texto = " ".join([perfil.get("biography") or "", perfil.get("website") or ""] +
                     [m.get("caption") or "" for m in perfil.get("media", {}).get("data", [])]).lower()
    achados = [s for s in SINAIS_CIDADE.get(cidade, [cidade]) if s in texto]
    if bairro and bairro.lower() in texto:
        achados.append(bairro.lower())
    return achados


def main(entrada, saida):
    parar = False
    lojas = json.load(open(entrada, encoding="utf-8"))
    resultados = []
    for loja in lojas:
        tentativas, achado = [], None
        for h in loja.get("handles", []) + [v for v in variacoes(loja["nome"], loja["cidade"])
                                             if v not in loja.get("handles", [])]:
            try:
                perfil, erro = business_discovery(h.lstrip("@"), CAMPOS)
            except LimiteAPI as e:
                print(f"PARADO: {e}. Nada mais e consultado nesta execucao.", file=sys.stderr)
                parar = True
                tentativas.append({"handle": h, "resultado": "nao consultado: limite"})
                break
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
        print(f"{loja['nome'][:30]:30} -> @{st}  ({len(tentativas)} tentativas)")
        if parar:
            break
    json.dump(resultados, open(saida, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
