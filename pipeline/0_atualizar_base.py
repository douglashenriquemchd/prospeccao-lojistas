"""Etapa 0 - Atualizador da base da Receita (mensal).

Uso:
  python3 pipeline/0_atualizar_base.py baixar <AAAA-MM> <pasta_saida>
      Baixa os 10 arquivos de Estabelecimentos em paralelo e guarda so as UFs ativas
      (config/receita.json) com CNAE de varejo, CNAE de concorrente ou palavra-chave no nome.
      Grava <pasta>/est0..9.csv (UTF-8, ';') e <pasta>/status. ~5 GB de download, ~1 h.
  python3 pipeline/0_atualizar_base.py baixados <pasta> <leads.json> <saida.sql>
      <leads.json> = [{"id":..,"cnpj":..}] exportado do Supabase. Lead cujo CNPJ nao esta mais
      ATIVO na base nova -> descartado com motivo (CLAUDE.md: CNPJ baixado -> descartado).
Arquivos baixados sao dados nao confiaveis: o filtro so le texto CSV, nunca executa nada.
"""
import concurrent.futures as cf, csv, glob, io, json, os, re, subprocess, sys, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import RAIZ, normalizar_texto
from sql import Lote
import perfil

CFG = json.load(open(RAIZ / "config/receita.json", encoding="utf-8"))
SIT = {"01": "NULA", "02": "ATIVA", "03": "SUSPENSA", "04": "INAPTA", "08": "BAIXADA"}


def palavras():
    """Palavras de nome de TODAS as empresas configuradas (config/empresas/*/perfil.json)."""
    termos = set()
    for e in perfil.todas():
        termos |= set(perfil.atual(e)["receita"]["palavras_nome"])
        for nivel in perfil.carregar("icp", e)["palavras_chave_nome"].values():
            for t in nivel.get("termos", []) if isinstance(nivel, dict) else []:
                termos.add(normalizar_texto(t).upper())
    return re.compile("|".join(sorted(re.escape(t) for t in termos if len(t) >= 4)))


def filtro_receita():
    """UFs e CNAEs (alvo + concorrentes) somados de todas as empresas."""
    ufs, cnaes = set(), set()
    for e in perfil.todas():
        r = perfil.atual(e)["receita"]
        ufs |= set(r["ufs_ativas"]); cnaes |= set(r["cnaes_alvo"]) | set(r["cnaes_concorrentes"])
    return ufs, cnaes


def filtrar(i, mes, pasta):
    url = f"{CFG['url_base']}/{mes}/Estabelecimentos{i}.zip"
    zpath = Path(pasta) / f"_tmp{i}.zip"
    subprocess.run(["curl", "-sS", "--retry", "3", "-u", CFG["token_compartilhamento"] + ":", "-o", str(zpath), url], check=True)
    kw = palavras()
    ufs, cnaes = filtro_receita()
    n = k = 0
    with zipfile.ZipFile(zpath) as z, open(Path(pasta) / f"est{i}.csv", "w", encoding="utf-8", newline="") as out:
        w = csv.writer(out, delimiter=";", lineterminator="\n")
        for line in io.TextIOWrapper(z.open(z.namelist()[0]), encoding="latin-1", newline=""):
            n += 1
            r = next(csv.reader([line], delimiter=";"))
            if len(r) < 28 or r[19] not in ufs:
                continue
            if r[11] in cnaes or cnaes & set(r[12].split(",")) or kw.search((r[4] or "").upper()):
                w.writerow(r); k += 1
    zpath.unlink()
    return i, n, k


def baixar(mes, pasta):
    os.makedirs(pasta, exist_ok=True)
    with cf.ThreadPoolExecutor(5) as ex, open(Path(pasta) / "status", "a") as st:
        for fut in cf.as_completed([ex.submit(filtrar, i, mes, pasta) for i in range(CFG["arquivos"])]):
            try:
                i, n, k = fut.result(); st.write(f"ok {i} linhas={n} selecionadas={k}\n")
            except Exception as e:  # um arquivo com falha nao para os outros; o Maestro ve no status
                st.write(f"falha {e}\n")
            st.flush()


def baixados(pasta, leads_json, saida):
    leads = {l["cnpj"]: l["id"] for l in json.load(open(leads_json, encoding="utf-8")) if l.get("cnpj")}
    sit = {}
    for f in glob.glob(str(Path(pasta) / "est*.csv")):
        for r in csv.reader(open(f, encoding="utf-8"), delimiter=";"):
            c = r[0] + r[1] + r[2]
            if c in leads:
                sit[c] = r[5]
    s = Lote("0_atualizar_base"); n = 0
    for c, lid in leads.items():
        if c in sit and sit[c] != "02":
            s.atualizar({"status": "descartado", "cnpj_situacao": SIT.get(sit[c], sit[c]),
                         "motivo_descarte": f"CNPJ {SIT.get(sit[c], sit[c])} na base da Receita"}, lead_id=lid)
            n += 1
    s.execucao(None, {"descartados_por_situacao": n, "nao_encontrados_no_filtro": len(leads) - len(sit)})
    s.salvar(saida); print({"descartados": n, "nao_encontrados_no_filtro": len(leads) - len(sit)})


if __name__ == "__main__":
    {"baixar": baixar, "baixados": baixados}[sys.argv[1]](*sys.argv[2:])
