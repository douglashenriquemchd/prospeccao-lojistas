"""Detecta marcas de pijama de terceiros citadas no bio e nos posts de uma loja.

Usado pelo Analista de redes: loja que divulga marca de pijama de terceiros ja compra pijama no
atacado e e multimarca (+1 na nota, ver config/icp.json) e ganha a marca "cliente de concorrente".
Dicionario: marcas vigiadas (config/concorrentes.json, termos_post) + config/marcas_pijama.json.
Regra contra alarme falso: marca de nome comum (ambiguo) so conta pelo @/nome junto ou com
palavra de pijama perto (ate 60 caracteres). Uso avulso:
  python3 pipeline/marcas_citadas.py <evidencias.json>
"""
import json, re, sys, unicodedata
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
JANELA = 60


def _norm(t):
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", t)


def _dicionario():
    c = json.loads((RAIZ / "config/concorrentes.json").read_text(encoding="utf-8"))
    p = json.loads((RAIZ / "config/marcas_pijama.json").read_text(encoding="utf-8"))
    amb = set(p.get("ambiguas_das_vigiadas", []))
    marcas = [{"nome": m["nome"], "instagram": m.get("instagram"), "termos": m.get("termos_post", []),
               "ambiguo": m["nome"] in amb} for m in c["marcas"]] + p["marcas"]
    nossas = [_norm(t) for m in c.get("marcas_proprias", []) for t in m["termos_nome"]]
    out = []
    for m in marcas:
        if any(n in _norm(m["nome"]) for n in nossas):
            continue
        for t in m["termos"]:
            tn = _norm(t)
            junto = " " not in tn and len(tn) >= 7   # handle ou nome junto: "lualuaoficial", "corcomamor"
            out.append((m["nome"], (m.get("instagram") or "").lower(), m["ambiguo"] and not junto,
                        re.compile(r"(?<![a-z0-9])@?" + re.escape(tn) + r"(?![a-z0-9])")))
    pij = re.compile("|".join(re.escape(_norm(w)) for w in p["palavras_pijama"]))
    return out, pij


DIC, PIJAMA = _dicionario()


def detectar(perfil):
    """perfil: dict do Business Discovery (username, biography, media.data[].caption/permalink)."""
    if not perfil:
        return []
    usuario = (perfil.get("username") or "").lower()
    fontes = [("bio", perfil.get("biography"), None)] + [
        ("post", m.get("caption"), m.get("permalink")) for m in (perfil.get("media") or {}).get("data", [])]
    achados = {}
    for marca, handle, exige_pijama, rx in DIC:
        if handle and handle == usuario:
            continue  # o perfil e da propria marca
        if marca in achados:
            continue
        for tipo, texto, link in fontes:
            t = _norm(texto)
            for mt in rx.finditer(t):
                arroba = mt.group(0).startswith("@")
                perto = t[max(0, mt.start() - JANELA):mt.end() + JANELA]
                if exige_pijama and not arroba and not PIJAMA.search(perto):
                    continue
                ini = max(0, mt.start() - 40)
                achados[marca] = {"marca": marca, "onde": tipo, "link": link,
                                  "trecho": t[ini:mt.end() + 40].strip()}
                break
            if marca in achados:
                break
    return list(achados.values())


if __name__ == "__main__":
    for loja in json.load(open(sys.argv[1], encoding="utf-8")):
        r = detectar(loja.get("instagram"))
        ig = (loja.get("instagram") or {}).get("username", "-")
        print(f"{loja['nome'][:28]:28} @{ig:24} {', '.join(x['marca'] for x in r) or '-'}")
        for x in r:
            print(f"   {x['onde']}: ...{x['trecho']}... {x['link'] or ''}")
