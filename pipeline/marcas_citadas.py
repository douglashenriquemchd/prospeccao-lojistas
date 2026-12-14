"""Detecta marcas de pijama de terceiros citadas no bio e nos posts de uma loja.

Usado pelo Analista de redes: loja que divulga marca concorrente ja compra pijama no
atacado e e multimarca (+1 na nota, ver config/icp.json). Dicionario em
config/concorrentes.json (termos_post). Uso avulso:
  python3 pipeline/marcas_citadas.py <evidencias.json>
"""
import json, re, sys, unicodedata
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

def _norm(t):
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", t)

def _dicionario():
    c = json.loads((RAIZ / "config/concorrentes.json").read_text(encoding="utf-8"))
    out = []
    for m in c["marcas"]:
        for t in m.get("termos_post", []):
            out.append((m["nome"], (m.get("instagram") or "").lower(),
                        re.compile(r"(?<![a-z0-9])@?" + re.escape(_norm(t)) + r"(?![a-z0-9])")))
    return out

DIC = _dicionario()

def detectar(perfil):
    """perfil: dict do Business Discovery (username, biography, media.data[].caption/permalink)."""
    if not perfil:
        return []
    usuario = (perfil.get("username") or "").lower()
    fontes = [("bio", perfil.get("biography"), None)] + [
        ("post", m.get("caption"), m.get("permalink")) for m in (perfil.get("media") or {}).get("data", [])]
    achados = {}
    for marca, handle, rx in DIC:
        if handle and handle == usuario:
            continue  # o perfil e da propria marca
        for tipo, texto, link in fontes:
            t = _norm(texto)
            mt = rx.search(t)
            if mt:
                ini = max(0, mt.start() - 40)
                achados.setdefault(marca, {"marca": marca, "onde": tipo, "link": link,
                                           "trecho": t[ini:mt.end() + 40].strip()})
    return list(achados.values())

if __name__ == "__main__":
    for loja in json.load(open(sys.argv[1], encoding="utf-8")):
        r = detectar(loja.get("instagram"))
        ig = (loja.get("instagram") or {}).get("username", "-")
        print(f"{loja['nome'][:28]:28} @{ig:24} {', '.join(x['marca'] for x in r) or '-'}")
        for x in r:
            print(f"   {x['onde']}: ...{x['trecho']}... {x['link'] or ''}")
