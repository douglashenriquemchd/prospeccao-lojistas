"""Analista de concorrentes, fonte 1: base da Receita (sem internet).

Lista estabelecimentos ativos com CNAE de confeccao ou atacado de vestuario
(principal ou secundario) e palavra ligada a pijama/sleepwear no nome fantasia.
Uso: python3 pipeline/concorrentes_receita.py <pasta_est_csv> <saida.csv> [Municipios.csv]
Limite conhecido: so ve o nome fantasia (a razao social fica no arquivo
Empresas da Receita, ainda nao baixado).
"""
import csv, glob, json, os, re, sys, unicodedata

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICP = json.load(open(os.path.join(RAIZ, "config", "icp.json"), encoding="utf-8"))
PREFIXOS = ("4642", "1411", "1412", "1413", "1414")
NOME_CNAE = {"4642": "atacado vestuario", "1411": "confeccao roupa intima",
             "1412": "confeccao vestuario", "1413": "confeccao sob medida", "1414": "confeccao acessorios"}
MUNIC = {}  # carregado da tabela Municipios da Receita (3o argumento opcional)

def norm(t):
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", t)).strip()

CONC = json.load(open(os.path.join(RAIZ, "config", "concorrentes.json"), encoding="utf-8"))
PROPRIAS = [re.compile(r"\b" + re.escape(norm(t)) + r"\b") for m in CONC["marcas_proprias"] for t in m["termos_nome"]]
TERMOS = []
for nivel in ("forte", "medio"):
    for t in ICP["palavras_chave_nome"][nivel]["termos"]:
        TERMOS.append((nivel, re.compile(r"\b" + re.escape(norm(t)) + r"\b")))

def main(pasta, saida, tabela_mun=None):
    if tabela_mun:
        with open(tabela_mun, encoding="latin-1", newline="") as fh:
            MUNIC.update({r[0]: r[1].title() for r in csv.reader(fh, delimiter=";") if len(r) > 1})
    linhas = []
    for f in sorted(glob.glob(os.path.join(pasta, "est*.csv"))):
        with open(f, encoding="latin-1", newline="") as fh:
            for c in csv.reader(fh, delimiter=";"):
                if len(c) < 28 or c[5] != "02":
                    continue
                cnaes = [c[11]] + [x for x in c[12].split(",") if x]
                conc = [x for x in cnaes if x.startswith(PREFIXOS)]
                if not conc:
                    continue
                nome = norm(c[4])
                if any(r.search(nome) for r in PROPRIAS):
                    continue
                achou = [(n, r.pattern) for n, r in TERMOS if r.search(nome)]
                if not achou:
                    continue
                forte = any(n == "forte" for n, _ in achou)
                linhas.append({
                    "cnpj": c[0] + c[1] + c[2], "matriz": "sim" if c[3] == "1" else "filial",
                    "nome_fantasia": c[4].strip(), "municipio_cod": c[20],
                    "municipio": MUNIC.get(c[20], ""), "bairro": c[17].strip(),
                    "cnae_principal": c[11], "cnaes_concorrente": ",".join(conc),
                    "tipo": "; ".join(sorted({NOME_CNAE[x[:4]] for x in conc})),
                    "palavra": "forte" if forte else "medio",
                    "abertura": c[10], "email_dominio": (c[27].split("@")[-1].lower() if "@" in c[27] else ""),
                })
    linhas.sort(key=lambda r: (r["palavra"] != "forte", r["municipio_cod"], r["nome_fantasia"]))
    with open(saida, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(linhas[0].keys()) if linhas else ["cnpj"])
        w.writeheader(); w.writerows(linhas)
    print(f"{len(linhas)} estabelecimentos concorrentes -> {saida}")

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
