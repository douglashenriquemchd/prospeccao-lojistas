"""Etapa 1 - Coleta: importa um CSV de leads para o banco (status 'bruto' ou 'descartado').

Uso:  python3 pipeline/1_coleta.py dados/entrada/leads_florianopolis.csv [--config config/regioes/florianopolis.json]

- Nao acessa a internet.
- O CSV original nao e alterado.
- Rodar de novo e seguro: leads ja existentes (mesmo nome+cidade ou mesmo telefone) sao ignorados.
- Cada dado importado fica com a origem registrada (LGPD).
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import (RAIZ, bloqueado_por_opt_out, carregar_json, conectar,  # noqa: E402
                   normalizar_telefone, normalizar_texto)

ETAPA = "coleta"


def mapear_status(status_csv):
    """Status do CSV -> (status do banco, prioridade, suspeita_descarte?)."""
    s = normalizar_texto(status_csv)
    if s == "descartado":
        return "descartado", 0, False
    if s.startswith("descartar"):        # 'descartar (a confirmar)': nao descarta sem confirmacao
        return "bruto", 0, True
    if s.startswith("a verificar"):
        return "bruto", 1 if "prioridade" in s else 0, False
    return "bruto", 0, False             # desconhecido: entra como bruto e fica registrado


def separar_canal(valor):
    """Coluna instagram_ou_site -> (tipo, valor_normalizado) ou (None, observacao)."""
    v = (valor or "").strip()
    if not v:
        return None, None
    low = v.lower()
    if low in ("sem site",):
        return None, "sem site (segundo a coleta)"
    if "whatsapp" in low and "." not in low:
        return None, f"coleta indica: {v}"
    if v.startswith("@"):
        return "instagram", "@" + v[1:].strip().lower()
    m = re.match(r"(?:https?://)?(?:www\.)?instagram\.com/([^/?#\s]+)", low)
    if m:
        return "instagram", "@" + m.group(1)
    m = re.match(r"(?:https?://)?(?:www\.)?facebook\.com/([^/?#\s]+)", low)
    if m:
        return "facebook", "https://facebook.com/" + m.group(1)
    if re.match(r"(?:https?://)?[a-z0-9.-]+\.[a-z]{2,}(/.*)?$", low):
        url = low if low.startswith("http") else "https://" + low
        return "site", url.rstrip("/")
    return None, f"coleta indica: {v}"


def escolher_lote(cidade_norm, cfg):
    for lote in cfg["lotes"]:
        if cidade_norm in lote["cidades"]:
            return lote["id"]
    for lote in cfg["lotes"]:
        if "*" in lote["cidades"]:
            return lote["id"]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--config", default=str(RAIZ / "config/regioes/florianopolis.json"))
    args = ap.parse_args()

    csv_path = Path(args.csv)
    cfg = carregar_json(args.config)
    origem = f"CSV {csv_path.name}"
    con = conectar()

    for lote in cfg["lotes"]:
        con.execute("INSERT OR IGNORE INTO lotes (id, descricao, regiao, onda) VALUES (?,?,?,?)",
                    (lote["id"], lote["descricao"], lote["regiao"], lote["onda"]))

    resumo = {"lidos": 0, "importados": 0, "duplicados": [], "opt_out": [], "status": {}}
    with csv_path.open(encoding="utf-8-sig", newline="") as f:  # utf-8-sig aceita o BOM do Excel
        for linha_num, row in enumerate(csv.DictReader(f), start=2):
            resumo["lidos"] += 1
            nome = row["nome"].strip()
            cidade = row["cidade"].strip()
            nome_n, cidade_n = normalizar_texto(nome), normalizar_texto(cidade)
            tel, tel_tipo = normalizar_telefone(row.get("telefone_google"))
            canal_tipo, canal_valor = separar_canal(row.get("instagram_ou_site"))
            insta = canal_valor if canal_tipo == "instagram" else None

            if bloqueado_por_opt_out(con, telefone=tel, nome_cidade=f"{nome_n}|{cidade_n}", instagram=insta):
                resumo["opt_out"].append(nome)
                continue

            dup = con.execute("SELECT id FROM leads WHERE nome_normalizado=? AND cidade_normalizada=?",
                              (nome_n, cidade_n)).fetchone()
            if not dup and tel:
                dup = con.execute("SELECT lead_id AS id FROM canais WHERE tipo='telefone' AND valor=?",
                                  (tel,)).fetchone()
            if dup:
                resumo["duplicados"].append(f"{nome} (linha {linha_num}) = lead #{dup['id']}")
                continue

            status, prioridade, suspeita = mapear_status(row["status"])
            motivo_csv = (row.get("motivo") or "").strip() or None
            obs = [f"status na coleta: {row['status'].strip()}"]
            if canal_tipo is None and canal_valor:
                obs.append(canal_valor)
            if motivo_csv and status != "descartado" and not suspeita:
                obs.append(f"nota da coleta: {motivo_csv}")

            uf = cfg.get("uf_por_cidade", {}).get(cidade_n)
            cur = con.execute(
                """INSERT INTO leads (nome, nome_normalizado, cidade, cidade_normalizada, uf, bairro, lote_id,
                       tipo_declarado, status, motivo_descarte, prioridade, suspeita_descarte, observacao,
                       proxima_acao, origem_registro)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (nome, nome_n, cidade, cidade_n, uf, (row.get("bairro") or "").strip() or None,
                 escolher_lote(cidade_n, cfg), (row.get("tipo") or "").strip() or None,
                 status, motivo_csv if status == "descartado" else None, prioridade,
                 motivo_csv if suspeita else None, " | ".join(obs),
                 (row.get("proxima_acao") or "").strip() or None, f"{origem}, linha {linha_num}"),
            )
            lead_id = cur.lastrowid
            con.execute("INSERT INTO historico_status (lead_id, de_status, para_status, etapa, motivo) "
                        "VALUES (?,?,?,?,?)",
                        (lead_id, None, status, ETAPA,
                         motivo_csv if status == "descartado" else f"importado de {origem}"))

            if tel:
                con.execute("INSERT INTO canais (lead_id, tipo, valor, valor_original, detalhe, origem) "
                            "VALUES (?,?,?,?,?,?)",
                            (lead_id, "telefone", tel, row["telefone_google"], tel_tipo,
                             f"Google (via {origem}, coluna telefone_google)"))
            if canal_tipo:
                con.execute("INSERT INTO canais (lead_id, tipo, valor, valor_original, origem) VALUES (?,?,?,?,?)",
                            (lead_id, canal_tipo, canal_valor, row["instagram_ou_site"],
                             f"{origem}, coluna instagram_ou_site"))
            if uf:
                con.execute("INSERT INTO evidencias (lead_id, etapa, campo, valor, fonte) VALUES (?,?,?,?,?)",
                            (lead_id, ETAPA, "uf", uf, "inferido: municipio de SC (config da regiao)"))
            if motivo_csv:
                con.execute("INSERT INTO evidencias (lead_id, etapa, campo, valor, fonte) VALUES (?,?,?,?,?)",
                            (lead_id, ETAPA, "nota_coleta", motivo_csv, f"{origem}, coluna motivo"))

            resumo["importados"] += 1
            chave = status + (" (suspeita de descarte)" if suspeita else "")
            resumo["status"][chave] = resumo["status"].get(chave, 0) + 1

    con.execute("INSERT INTO execucoes (etapa, resumo) VALUES (?,?)",
                (ETAPA, json.dumps(resumo, ensure_ascii=False)))
    con.commit()
    print(json.dumps(resumo, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
