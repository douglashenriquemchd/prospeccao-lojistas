"""Analista de concorrentes, fonte 2: Instagram das marcas (API oficial, Business Discovery).

Uso: python3 pipeline/concorrentes_instagram.py <marcas.json> <saida.json>
  marcas.json: lista de {"nome", "cidade", "handles": [opcional]}
Para cada marca testa @ conhecidos e variacoes do nome, le bio e 25 ultimos posts e
registra: sinais de venda no atacado/revenda, @ citados (possiveis lojas), site,
e se a bio confirma SC. So leitura de dados publicos. Para ao atingir o limite do
config/maestro.json (perfis por execucao) ou uso da API acima de 60%.
"""
import json, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
IG, API = "17841402117354325", "https://graph.facebook.com/v27.0"
LIM = json.loads((RAIZ / "config/maestro.json").read_text(encoding="utf-8"))["limites_por_etapa"]["analista_concorrentes"]
CAMPOS = "username,name,biography,website,followers_count,media_count,media.limit(25){caption,timestamp,permalink}"
RUIDO = {"modas", "moda", "confeccoes", "confeccao", "ltda", "me", "cia", "e", "de", "do", "da"}
ATACADO = re.compile(r"atacad|revend|lojist|representant|multimarc|pedido m[ií]nimo|seja (um|uma|nosso|nossa)|catalogo|catálogo|direto da f[aá]brica|f[aá]brica", re.I)
SC = re.compile(r"\bsc\b|santa catarina|\(4[789]\)|\b4[789] 9", re.I)

def palavras(nome):
    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower().replace("&", " e ")
    return re.sub(r"[^a-z0-9]+", " ", s).split()

def variacoes(nome):
    w = palavras(nome); w2 = [x for x in w if x not in RUIDO] or w
    out = []
    for ws in (w, w2):
        for sep in ("", ".", "_"):
            out.append(sep.join(ws))
    out += [w2 and "".join(w2) + s for s in ("oficial", "_oficial", "sc")]
    vist = []
    for h in out:
        if h and 3 <= len(h) <= 30 and h not in vist:
            vist.append(h)
    return vist[:8]

uso = 0
def consultar(h):
    global uso
    q = f"business_discovery.username({h}){{{CAMPOS}}}"
    url = f"{API}/{IG}?fields={urllib.parse.quote(q, safe='(){},.')}"
    try:
        with urllib.request.urlopen(url, timeout=40) as r:
            d = json.loads(r.read())
            for v in json.loads(r.headers.get("X-Business-Use-Case-Usage") or "{}").values():
                for x in v:
                    uso = max(uso, x.get("call_count", 0), x.get("total_time", 0), x.get("total_cputime", 0))
            return d.get("business_discovery")
    except urllib.error.HTTPError as e:
        err = json.loads(e.read() or b"{}").get("error", {})
        if err.get("code") in (4, 17, 32, 613, 80002) or "limit" in (err.get("message") or "").lower():
            raise RuntimeError("limite da API da Meta: " + err.get("message", ""))
        return None
    finally:
        time.sleep(3)

def analisar(p, cidade):
    posts = p.get("media", {}).get("data", [])
    textos = [p.get("biography") or ""] + [m.get("caption") or "" for m in posts]
    sinais = sorted({m.group(0).lower() for t in textos for m in ATACADO.finditer(t)})
    citados = sorted({h.lower().rstrip(".") for t in textos for h in re.findall(r"@([A-Za-z0-9_.]{3,30})", t)} - {p["username"].lower()})
    bio = p.get("biography") or ""
    return {
        "username": p["username"], "nome": p.get("name"), "seguidores": p.get("followers_count"),
        "posts": p.get("media_count"), "site": p.get("website"), "bio": bio,
        "ultimo_post": posts[0]["timestamp"][:10] if posts else None,
        "sinais_atacado": sinais, "arrobas_citados": citados,
        "sc_confirmado": bool(SC.search(bio) or (cidade and cidade.lower() in bio.lower())),
        "evidencias": [m["permalink"] for m in posts if ATACADO.search(m.get("caption") or "")][:5],
    }

def main(entrada, saida):
    marcas = json.load(open(entrada, encoding="utf-8"))
    res, achados = [], 0
    for m in marcas:
        if achados >= LIM["perfis_instagram_por_execucao"] or uso > 60:
            res.append({"marca": m["nome"], "status": "adiado (limite da execucao)"}); continue
        tentados, perfil = [], None
        for h in m.get("handles", []) + variacoes(m["nome"]):
            if h in tentados:
                continue
            tentados.append(h)
            perfil = consultar(h)
            if perfil:
                break
        if perfil:
            achados += 1
            r = analisar(perfil, m.get("cidade"))
            r.update({"marca": m["nome"], "cidade_receita": m.get("cidade"),
                      "status": "encontrado" if r["sc_confirmado"] else "encontrado - cidade a verificar"})
        else:
            r = {"marca": m["nome"], "status": "nao encontrado", "tentados": tentados}
        res.append(r)
        print(f"{m['nome'][:30]:30} -> {r['status']} {('@' + r['username']) if perfil else ''} | uso {uso}%")
    json.dump(res, open(saida, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

if __name__ == "__main__":
    main(*sys.argv[1:3])
