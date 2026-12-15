"""Etapa 1 - Cacador: monta um lote novo a partir do pre-filtro da Receita.

Uso:
  python3 pipeline/1_cacador.py <prefiltro.csv> <ja_no_banco.json> <saida.sql> <entrada_redes.json>
         --lote ID --descricao TXT --cidade NOME --uf UF [--regiao R] [--onda O] [--n 40] [--faixas A,B]

<ja_no_banco.json>: exportado do Supabase pelo agente com a consulta SQL_JA_NO_BANCO abaixo
(cnpjs, telefones e nomes ja usados + opt-out). Regras (config/maestro.json):
  - maior pontuacao primeiro; so lojas com nome fantasia (sem nome nao ha como achar o Instagram);
  - dedup por CNPJ, CNPJ basico (filiais = um contato), telefone e nome+cidade; opt-out = nunca;
  - tamanho do lote entre tamanho_min e tamanho_max.
Nao usa internet. Saida: SQL (lote + leads 'bruto' + canais com origem Receita) e a entrada do coletor de redes.
"""
import argparse, csv, json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import normalizar_texto, normalizar_telefone, RAIZ
from sql import Lote, q
import redes_coletar

SQL_JA_NO_BANCO = """select json_build_object(
 'cnpjs', (select coalesce(json_agg(cnpj),'[]') from leads where cnpj is not null),
 'telefones', (select coalesce(json_agg(valor),'[]') from canais where tipo in ('telefone','whatsapp')),
 'nomes', (select coalesce(json_agg(nome_normalizado||'|'||cidade_normalizada),'[]') from leads),
 'opt_out', (select coalesce(json_agg(json_build_object('tipo',tipo,'valor',valor)),'[]') from opt_out))"""


def main():
    a = argparse.ArgumentParser()
    for p in ("prefiltro", "ja_no_banco", "saida_sql", "saida_entrada"):
        a.add_argument(p)
    a.add_argument("--lote", required=True); a.add_argument("--descricao", required=True)
    a.add_argument("--cidade", required=True); a.add_argument("--uf", required=True)
    a.add_argument("--regiao"); a.add_argument("--onda")
    a.add_argument("--n", type=int); a.add_argument("--faixas", default="A,B")
    o = a.parse_args()

    cfg = json.load(open(RAIZ / "config/maestro.json", encoding="utf-8"))["lote"]
    n = max(cfg["tamanho_min"], min(o.n or cfg["tamanho_max"], cfg["tamanho_max"]))
    ja = json.load(open(o.ja_no_banco, encoding="utf-8"))
    cnpjs = set(ja["cnpjs"]); basicos = {c[:8] for c in cnpjs}
    tels = set(ja["telefones"]); nomes = set(ja["nomes"])
    opt = {(x["tipo"], x["valor"]) for x in ja["opt_out"]}
    cid_n = normalizar_texto(o.cidade)

    linhas = [r for r in csv.DictReader(open(o.prefiltro, encoding="utf-8"))
              if r["faixa"] in o.faixas.split(",") and not r["motivo_exclusao"] and r["nome_fantasia"].strip()]
    pri = json.loads((RAIZ / "config/icp.json").read_text(encoding="utf-8")).get("prioridade_na_fila", {})
    termos, nao = set(pri.get("termos", [])), set(pri.get("nao_priorizar", []))
    fortes = set(pri.get("termos_fortes", []))
    fora = json.loads((RAIZ / "config/icp.json").read_text(encoding="utf-8")).get("fora_do_ramo", {})
    fora_pal, fora_cnae = set(fora.get("palavras", [])), tuple(fora.get("cnae_principal_prefixos", []))
    def fora_do_ramo(r):  # colchoes, moveis, calcados (config/icp.json -> fora_do_ramo)
        txt = normalizar_texto(r["nome_fantasia"] + " " + re.sub(r"[@._-]", " ", r.get("email", "")))
        return bool(set(txt.split()) & fora_pal) or (bool(fora_cnae) and r.get("cnae_principal", "").startswith(fora_cnae))
    def prioridade(r):  # 0 = termo forte, 1 = outro termo do ICP, 2 = generica
        w = set(normalizar_texto(r["nome_fantasia"]).split())
        if w & nao: return 2
        return 0 if w & fortes else 1 if w & termos else 2
    # mesma faixa: nome com palavra do ICP primeiro (config/icp.json -> prioridade_na_fila), depois maior pontuacao
    if pri.get("apenas_termos_fortes"):  # aprovado em 15/12/2026: so nomes com termo forte
        linhas = [r for r in linhas if prioridade(r) == 0]
    linhas.sort(key=lambda r: (r["faixa"], prioridade(r), -int(r["pontos"]), r["abertura"]))

    escolhidos, pulos = [], {"fora_do_ramo": 0, "ja_no_banco": 0, "filial": 0, "telefone": 0, "nome": 0, "opt_out": 0}
    for r in linhas:
        if len(escolhidos) >= n:
            break
        if fora_do_ramo(r): pulos["fora_do_ramo"] += 1; continue
        cnpj = r["cnpj"]; tel, _ = normalizar_telefone(r["telefone"]); nn = normalizar_texto(r["nome_fantasia"])
        if ("cnpj", cnpj) in opt or (tel and ("telefone", tel) in opt) or ("nome_cidade", f"{nn}|{cid_n}") in opt:
            pulos["opt_out"] += 1; continue
        if cnpj in cnpjs: pulos["ja_no_banco"] += 1; continue
        if cnpj[:8] in basicos: pulos["filial"] += 1; continue
        if tel and tel in tels: pulos["telefone"] += 1; continue
        if f"{nn}|{cid_n}" in nomes: pulos["nome"] += 1; continue
        escolhidos.append(r); basicos.add(cnpj[:8]); nomes.add(f"{nn}|{cid_n}")
        if tel: tels.add(tel)

    s = Lote("1_cacador")
    s.add(f"insert into lotes (id, descricao, regiao, onda) values ({q(o.lote)}, {q(o.descricao)}, "
          f"{q(o.regiao)}, {q(o.onda)}) on conflict (id) do nothing")
    entrada = []
    for r in escolhidos:
        nome = r["nome_fantasia"].strip().title()
        origem = f"receita:prefiltro faixa {r['faixa']} ({r['pontos']} pts: {r['sinais']})"
        s.add("insert into leads (nome, nome_normalizado, cidade, cidade_normalizada, uf, bairro, lote_id, status, "
              "cnpj, cnae_principal, prioridade, origem_registro) values "
              f"({q(nome)}, {q(normalizar_texto(nome))}, {q(o.cidade)}, {q(cid_n)}, {q(o.uf)}, {q(r['bairro'].title())}, "
              f"{q(o.lote)}, 'bruto', {q(r['cnpj'])}, {q(r['cnae_principal'])}, {q(r['faixa'] == 'A')}, {q(origem)}) "
              "on conflict do nothing")
        tel, tipo = normalizar_telefone(r["telefone"])
        if tel:
            s.canal("telefone", tel, "receita:cadastro CNPJ", "a verificar", cnpj=r["cnpj"], detalhe=tipo, original=r["telefone"])
        if r["email"].strip():
            s.canal("email", r["email"].strip().lower(), "receita:cadastro CNPJ", "a verificar", cnpj=r["cnpj"])
        entrada.append({"cnpj": r["cnpj"], "nome": nome, "cidade": o.cidade, "bairro": r["bairro"].title(),
                        "handles": redes_coletar.variacoes(nome, o.cidade, r["email"])})
    resumo = {"lote": o.lote, "escolhidos": len(escolhidos), "candidatos": len(linhas), "pulados": pulos,
              "mensagens_enviadas": 0}
    s.execucao(o.lote, resumo); s.salvar(o.saida_sql)
    json.dump(entrada, open(o.saida_entrada, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(resumo, ensure_ascii=False))


if __name__ == "__main__":
    main()
