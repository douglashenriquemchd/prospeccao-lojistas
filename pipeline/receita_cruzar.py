"""Cruza estabelecimentos filtrados da base aberta da Receita (CNPJ) com os leads do banco.

Uso: python3 pipeline/receita_cruzar.py <pasta_com_est*.csv> <leads.json> <saida_dir>
  leads.json: exportado do Supabase com
  select json_agg(json_build_object('id',l.id,'nome',l.nome,'cidade_normalizada',l.cidade_normalizada,'status',l.status,
    'bairro',l.bairro,'tel',(select valor from canais where lead_id=l.id and tipo='telefone' limit 1))) from leads l where l.cnpj is null

Entrada: CSVs gerados pelo filtro (layout oficial 'Estabelecimentos', ';', sem cabecalho),
         ja restritos a UF=SC e CNAE 4781400 ou nome com palavra-chave.
Saida:
  - candidatos_cnpj.csv : ate 3 candidatos de CNPJ por lead, com pontuacao e motivo do match
  - novas_lojas.csv     : estabelecimentos ATIVOS do municipio-alvo que nao batem com nenhum lead
Nada e gravado no banco: o resultado vai para revisao. Match nao confirmado = 'a verificar'.
"""
import csv
import difflib
import glob
import re
import json
import sys
import unicodedata
from pathlib import Path

MUNICIPIOS = {"florianopolis": "8105", "sao jose": "8327", "itajai": "8161", "ilhota": "8139",
              "palhoca": "8233", "biguacu": "8045"}
SITUACAO = {"01": "NULA", "02": "ATIVA", "03": "SUSPENSA", "04": "INAPTA", "08": "BAIXADA"}
PALAVRAS_VAZIAS = {"ltda", "me", "epp", "eireli", "e", "de", "da", "do", "moda", "loja", "comercio"}
# Palavras comuns do setor/regiao: sozinhas nao identificam uma loja
GENERICAS = {"pijama", "pijamas", "lingerie", "lingeries", "intima", "intimas", "intimates", "praia",
             "beach", "wear", "beachwear", "outlet", "multimarcas", "multimarca", "store", "fashion",
             "boutique", "florianopolis", "floripa", "biquinis", "biquini", "atacado", "atacadao",
             "confeccoes", "roupas", "vestuario", "cia", "sleepwear", "noite"}
KW = re.compile(r"PIJAM|LINGER|INTIM|SLEEP|NOITE", re.I)


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join(w for w in re.sub(r"[^a-z0-9]+", " ", s).split() if w not in PALAVRAS_VAZIAS)


def similaridade(a, b):
    """0..1. Conta palavras inteiras em comum; nomes curtos ('ea', 'll') nao casam por substring."""
    if not a or not b:
        return 0.0
    seq = difflib.SequenceMatcher(None, a, b).ratio()
    if seq >= 0.92:                            # nome praticamente igual (ex.: 'pijamas pijamas')
        return round(seq, 2)
    ta = {t for t in a.split() if len(t) >= 3 and t not in GENERICAS}
    tb = {t for t in b.split() if len(t) >= 3 and t not in GENERICAS}
    if not ta or not tb or not (ta & tb):
        return 0.0
    cobertura = len(ta & tb) / min(len(ta), len(tb))   # palavras distintivas em comum
    return round(max(seq, 0.9 * cobertura), 2)


def fone(ddd, num):
    d = re.sub(r"\D", "", (ddd or "") + (num or ""))
    return "+55" + d if len(d) in (10, 11) else None


def ultimos8(tel):
    return re.sub(r"\D", "", tel or "")[-8:] or None


def main(pasta, db, saida):
    saida = Path(saida); saida.mkdir(parents=True, exist_ok=True)
    estab = []
    for f in sorted(glob.glob(f"{pasta}/est*.csv")):
        with open(f, encoding="utf-8", newline="") as fh:
            for r in csv.reader(fh, delimiter=";"):
                if len(r) < 28:
                    continue
                estab.append({
                    "cnpj": r[0] + r[1] + r[2], "matriz": "matriz" if r[3] == "1" else "filial",
                    "nome_fantasia": r[4], "situacao": SITUACAO.get(r[5], r[5]), "inicio": r[10],
                    "cnae_principal": r[11], "cnaes_secundarios": r[12],
                    "endereco": f"{r[13]} {r[14]}, {r[15]} {r[16]}".strip(), "bairro": r[17], "cep": r[18],
                    "municipio": r[20], "tel1": fone(r[21], r[22]), "tel2": fone(r[23], r[24]),
                    "email": r[27].lower(), "_n": norm(r[4]),
                })
    print(f"estabelecimentos filtrados: {len(estab)}")

    leads = json.load(open(db, encoding="utf-8")) or []

    cand_rows, usados = [], set()
    for ld in leads:
        mun = MUNICIPIOS.get(ld["cidade_normalizada"])
        n_lead, t_lead = norm(ld["nome"]), ultimos8(ld["tel"])
        pont = []
        for e in estab:
            if mun and e["municipio"] != mun:
                continue
            score, motivo = 0.0, []
            if t_lead and t_lead in {ultimos8(e["tel1"]), ultimos8(e["tel2"])}:
                score += 0.6; motivo.append("telefone igual")
            sim = similaridade(n_lead, e["_n"])
            if sim >= 0.6:
                score += 0.4 * sim; motivo.append(f"nome {sim:.2f}")
            if ld["bairro"] and norm(ld["bairro"]) == norm(e["bairro"]):
                score += 0.1; motivo.append("bairro igual")
            if score >= 0.35:
                pont.append((score, e, motivo))
        pont.sort(key=lambda x: -x[0])
        if not pont:
            cand_rows.append({"lead_id": ld["id"], "lead": ld["nome"], "status_lead": ld["status"],
                              "confianca": "sem candidato"})
        for score, e, motivo in pont[:3]:
            usados.add(e["cnpj"])
            cand_rows.append({
                "lead_id": ld["id"], "lead": ld["nome"], "status_lead": ld["status"],
                "confianca": "alta" if score >= 0.7 else "media" if score >= 0.5 else "baixa",
                "score": f"{score:.2f}", "motivo": "; ".join(motivo), "cnpj": e["cnpj"],
                "nome_fantasia": e["nome_fantasia"], "situacao": e["situacao"],
                "cnae_principal": e["cnae_principal"], "bairro": e["bairro"],
                "tel1": e["tel1"], "tel2": e["tel2"], "matriz": e["matriz"]})

    campos = ["lead_id", "lead", "status_lead", "confianca", "score", "motivo", "cnpj", "nome_fantasia",
              "situacao", "cnae_principal", "bairro", "tel1", "tel2", "matriz"]
    with open(saida / "candidatos_cnpj.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, campos); w.writeheader(); w.writerows(cand_rows)

    alvo = MUNICIPIOS["florianopolis"]
    novas = [e for e in estab if e["municipio"] == alvo and e["situacao"] == "ATIVA" and e["cnpj"] not in usados]
    novas.sort(key=lambda e: (not KW.search(e["nome_fantasia"]), e["cnae_principal"] != "4781400", e["nome_fantasia"]))
    campos_n = ["cnpj", "nome_fantasia", "palavra_chave", "cnae_principal", "cnaes_secundarios", "inicio",
                "endereco", "bairro", "cep", "tel1", "tel2", "email", "matriz"]
    with open(saida / "novas_lojas_florianopolis.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, campos_n, extrasaction="ignore"); w.writeheader()
        for e in novas:
            w.writerow({**e, "palavra_chave": "sim" if KW.search(e["nome_fantasia"]) else ""})

    por_conf = {}
    for r in cand_rows:
        por_conf.setdefault(r["confianca"], set()).add(r["lead_id"])
    print("leads por melhor confianca:", {k: len(v) for k, v in por_conf.items()})
    print(f"novas lojas ativas em Florianopolis: {len(novas)} "
          f"(com palavra-chave no nome: {sum(1 for e in novas if KW.search(e['nome_fantasia']))})")


if __name__ == "__main__":
    main(*sys.argv[1:4])
