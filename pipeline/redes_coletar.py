"""Etapa 3 (coleta de evidencias): acha o Instagram de cada loja e guarda bio, site e posts.

Uso: python3 pipeline/redes_coletar.py <entrada.json> <saida.json>
  entrada: lista de {"cnpj", "nome", "cidade", "bairro", "handles": [opcional, @ ja conhecidos],
           "handle_do_maps": opcional, "confirmado" = so tenta esse @ (vem do Localizador)}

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
          "media.limit(25){caption,timestamp,permalink,media_type}")
GENERICAS = {"ltda", "me", "epp", "eireli", "comercio", "de", "e", "da", "do"}
SINAIS_CIDADE = {
    "florianopolis": ["floripa", "florianopolis", "florianópolis", "fpolis", "fln", "ilha da magia",
                      "(48)", "48 9", "+55 48", "5548"],
}


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return [w for w in re.sub(r"[^a-z0-9]+", " ", s).split() if w not in GENERICAS]


def chave_cidade(cidade):
    return " ".join(norm(cidade))


def sufixos_cidade(cidade):
    """Apelidos da cidade usados em @ de lojas (config/regioes/apelidos.json) + o nome junto."""
    k = chave_cidade(cidade)
    try:
        ap = json.load(open(Path(__file__).resolve().parent.parent / "config/regioes/apelidos.json", encoding="utf-8"))
    except FileNotFoundError:
        ap = {}
    return ap.get(k, {}).get("sufixos", []) + [k.replace(" ", "")]


def handle_do_email(email, nome):
    """Muitas lojas usam o @ do Instagram no e-mail (ex.: zarabumbalagoa@gmail.com).
    Usa a parte antes do @ so se ela tiver uma palavra do nome da loja (evita nome de pessoa ou contador)."""
    local = (email or "").strip().lower().split("@")[0]
    if not re.fullmatch(r"[a-z0-9._]{3,30}", local) or local.strip("._") != local:
        return None
    palavras = [x for x in norm(nome) if len(x) >= 4]
    return local if any(x in local for x in palavras) else None


def variacoes(nome, cidade, email=None):
    w = norm(nome)
    if not w:
        return []
    do_email = handle_do_email(email, nome)
    base = ["".join(w), ".".join(w), "_".join(w)]
    if len(base[0]) > 24 and len(w) > 2:  # nome longo: tenta tambem so as 3 primeiras palavras
        base += ["".join(w[:3]), "".join(w[:2])]
    cid = sufixos_cidade(cidade)
    sufixos = [""] + cid + ["oficial", "store"]
    out = []
    for b in base:
        for s in sufixos:
            for sep in ([""] if not s else ["", "_", "."]):
                h = f"{b}{sep}{s}"
                if 3 <= len(h) <= 30 and h not in out:
                    out.append(h)
    # ordem: juntos sem sufixo, depois com cidade, depois o resto
    out.sort(key=lambda h: (0 if h == base[0] else 1 if h in base[3:] else 2 if any(c in h for c in cid) else 3, len(h)))
    if do_email:  # o @ tirado do e-mail vem primeiro
        out = [do_email] + [h for h in out if h != do_email]
    return out[:MAX_VARIACOES]


def cidade_bate(perfil, cidade, bairro):
    bruto = " ".join([perfil.get("biography") or "", perfil.get("website") or ""] +
                     [m.get("caption") or "" for m in perfil.get("media", {}).get("data", [])])
    texto = " ".join(norm(bruto)) + " " + bruto.lower()      # sem acento e original (para DDD)
    k = chave_cidade(cidade)
    sinais = SINAIS_CIDADE.get(k, []) + [k] + sufixos_cidade(cidade)
    achados = sorted({s for s in sinais if s and s in texto})
    b = chave_cidade(bairro or "")
    if len(b) >= 4 and b in texto:
        achados.append(b)
    return achados


def main(entrada, saida):
    parar = False
    lojas = json.load(open(entrada, encoding="utf-8"))
    resultados = []
    for loja in lojas:
        tentativas, achado = [], None
        fixos = loja.get("handles", [])
        lista = fixos + [v for v in variacoes(loja["nome"], loja["cidade"]) if v not in fixos]
        if loja.get("handle_do_maps") == "confirmado":
            lista = fixos          # @ veio da ficha do Maps ligada ao CNPJ: 1 consulta, sem adivinhar
        for h in lista[:max(MAX_VARIACOES, len(fixos))]:      # nunca mais tentativas que o limite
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
