"""Pre-filtro (etapa 1, sem internet): pontua estabelecimentos da base da Receita.

Uso: python3 pipeline/prefiltro.py <pasta_com_est*.csv> <codigo_municipio_rfb> <saida.csv>
     ex.: ... saida/ 8105 florianopolis_prefiltro.csv   (8105 = Florianopolis na tabela da Receita)

Regras em config/icp.json (palavras_chave_nome, sinais_cadastro). Nada e gravado no banco.
Faixas: A (>= 4 pontos), B (2-3), C (0-1), D (< 0). Excluidos saem com o motivo.
Limitacao: usa o nome fantasia (a razao social esta em outro arquivo da Receita, nao baixado).
"""
import csv
import glob
import json
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import perfil

RAIZ = Path(__file__).resolve().parent.parent
SITUACAO = {"01": "NULA", "02": "ATIVA", "03": "SUSPENSA", "04": "INAPTA", "08": "BAIXADA"}


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", s).split()) + " "


def tem_termo(nome_n, termo):
    t = norm(termo).strip()
    # palavra inteira, aceitando plural com 's'
    return re.search(rf"(?<![a-z0-9]){re.escape(t)}s?(?![a-z0-9])", nome_n) is not None


CONTADOR = re.compile(r"contab|contador|assessor|consult|escrit|fiscal|tribut|calculus|empresarial|gestao")


def faixa(p, tem_palavra_icp):
    if p >= 4 and tem_palavra_icp:
        return "A"
    return "B" if p >= 2 else "C" if p >= 0 else "D"


def dominios_de_contador(pasta, municipio, genericos, limite=3):
    """Dominio que aparece em mais de `limite` CNPJs (ou com nome de escritorio) e de contador, nao da loja."""
    cont = {}
    for f in glob.glob(f"{pasta}/est*.csv"):
        with open(f, encoding="utf-8", newline="") as fh:
            for r in csv.reader(fh, delimiter=";"):
                if len(r) >= 28 and r[20] == municipio and "@" in r[27]:
                    d = r[27].strip().lower().split("@")[-1]
                    cont[d] = cont.get(d, 0) + 1
    return {d for d, n in cont.items() if d not in genericos and (n > limite or CONTADOR.search(d))}


def main(pasta, municipio, saida):
    cfg = perfil.carregar("icp")
    alvo = set(perfil.atual()["receita"]["cnaes_alvo"])
    kw, sinais = cfg["palavras_chave_nome"], cfg["sinais_cadastro"]
    excl = tuple(sinais["excluir_cnaes_secundarios"]["prefixos"])
    genericos = set(sinais["email_dominio_proprio"]["dominios_genericos"])
    hoje = date.today()
    contadores = dominios_de_contador(pasta, municipio, genericos)
    conc = perfil.carregar("concorrentes")
    marcas_excl = [(norm(t), "loja de marca concorrente: " + m["nome"]) for m in conc["marcas"] for t in m.get("termos_nome", [])]
    marcas_excl += [(norm(t), "nossa marca: " + m["nome"]) for m in conc["marcas_proprias"] for t in m["termos_nome"]]

    redes_excl = [norm(t) for t in cfg.get("exclusao_redes_conhecidas", {}).get("termos", [])]
    neg = sinais.get("palavras_negativas_nome", {"termos": [], "peso": 0})
    rede = sinais.get("rede_filiais", {"min_unidades": 999, "peso": 0})
    unidades = {}
    for f in sorted(glob.glob(f"{pasta}/est*.csv")):
        with open(f, encoding="utf-8", newline="") as fh:
            for r in csv.reader(fh, delimiter=";"):
                if len(r) > 5 and r[5] == "02":
                    unidades[r[0]] = unidades.get(r[0], 0) + 1

    linhas, excluidos = [], {}
    for f in sorted(glob.glob(f"{pasta}/est*.csv")):
        with open(f, encoding="utf-8", newline="") as fh:
            for r in csv.reader(fh, delimiter=";"):
                if len(r) < 28 or r[20] != municipio:
                    continue
                situacao = SITUACAO.get(r[5], r[5])
                if situacao != "ATIVA":
                    continue
                cnaes = [r[11]] + [c for c in r[12].split(",") if c]
                vestuario = bool(alvo & set(cnaes))   # CNAE alvo da empresa (perfil -> receita.cnaes_alvo)
                motivo_excl = None
                if r[11].startswith(excl) or any(c.startswith(excl) for c in cnaes[1:]):
                    motivo_excl = "CNAE de atacado/confeccao (concorrente)"
                nome_n = norm(r[4])
                if not motivo_excl:
                    motivo_excl = next((mot for t, mot in marcas_excl if tem_termo(nome_n, t)), None)
                if not motivo_excl:
                    motivo_excl = next(("rede/franquia conhecida: " + t.strip() for t in redes_excl if tem_termo(nome_n, t)), None)
                pts, sinais_txt = 0, []
                negs = [t for t in neg["termos"] if tem_termo(nome_n, t)]
                if negs:
                    pts += neg["peso"]; sinais_txt.append(f"fora do ICP: {', '.join(negs)} ({neg['peso']})")
                n_unid = unidades.get(r[0], 1)
                if n_unid >= rede["min_unidades"]:
                    pts += rede["peso"]; sinais_txt.append(f"rede com {n_unid} unidades ativas em SC ({rede['peso']})")
                varejo = r[11].startswith("47")   # palavra-chave so vale para comercio varejista

                tem_icp = False
                for nivel in ("forte", "medio", "fraco"):
                    regra = kw[nivel]
                    if regra.get("so_com_cnae_vestuario") and not vestuario:
                        continue
                    if not (vestuario or varejo):
                        continue
                    achados = [t for t in regra["termos"] if tem_termo(nome_n, t)]
                    if achados and nivel in ("forte", "medio"):
                        tem_icp = True
                    if achados:
                        pts += regra["peso"]; sinais_txt.append(f"{nivel}: {', '.join(achados)} (+{regra['peso']})")

                if r[11] in alvo:
                    pts += 1; sinais_txt.append("CNAE principal vestuario (+1)")
                elif not vestuario and not sinais_txt:
                    continue  # entrou no filtro bruto por palavra antiga que nao pontua mais

                compl = norm(r[16])
                if any(tem_termo(compl, t.strip()) for t in sinais["endereco_comercial"]["termos_complemento"]):
                    pts += 1; sinais_txt.append("endereco comercial (+1)")
                elif any(tem_termo(compl, t.strip()) for t in sinais["endereco_residencial"]["termos_complemento"]):
                    pts -= 1; sinais_txt.append("endereco residencial (-1)")

                email = r[27].strip().lower()
                dominio = email.split("@")[-1] if "@" in email else ""
                if dominio in contadores:
                    sinais_txt.append(f"e-mail parece de contador: {dominio} (0)")
                elif dominio and dominio not in genericos:
                    pts += 1; sinais_txt.append(f"e-mail com dominio proprio: {dominio} (+1)")

                try:
                    abertura = date(int(r[10][:4]), int(r[10][4:6]), int(r[10][6:8]))
                    anos = (hoje - abertura).days / 365.25
                    if anos < 0.5:
                        pts -= 1; sinais_txt.append("aberta ha menos de 6 meses (-1)")
                    elif anos >= 3:
                        pts += 1; sinais_txt.append("aberta ha 3+ anos (+1)")
                except ValueError:
                    pass

                if motivo_excl:
                    excluidos[motivo_excl] = excluidos.get(motivo_excl, 0) + 1
                linhas.append({
                    "cnpj": r[0] + r[1] + r[2], "nome_fantasia": r[4],
                    "faixa": "EXCLUIDO" if motivo_excl else faixa(pts, tem_icp), "pontos": pts,
                    "sinais": "; ".join(sinais_txt), "motivo_exclusao": motivo_excl or "",
                    "cnae_principal": r[11], "abertura": r[10],
                    "endereco": f"{r[13]} {r[14]}, {r[15]} {r[16]}".strip(), "bairro": r[17], "cep": r[18],
                    "telefone": (r[21] + r[22]).strip(), "email": email,
                    "matriz_filial": "matriz" if r[3] == "1" else "filial",
                    "origem": "Receita Federal - dados abertos CNPJ (Estabelecimentos)",
                })

    ordem = {"A": 0, "B": 1, "C": 2, "D": 3, "EXCLUIDO": 4}
    linhas.sort(key=lambda x: (ordem[x["faixa"]], -x["pontos"], x["nome_fantasia"]))
    with open(saida, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, list(linhas[0].keys()) if linhas else ["cnpj"]); w.writeheader(); w.writerows(linhas)

    cont = {}
    for x in linhas:
        cont[x["faixa"]] = cont.get(x["faixa"], 0) + 1
    print(json.dumps({"municipio": municipio, "ativos_avaliados": len(linhas),
                      "por_faixa": {k: cont.get(k, 0) for k in ["A", "B", "C", "D", "EXCLUIDO"]},
                      "excluidos_por_motivo": excluidos}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(*sys.argv[1:4])
