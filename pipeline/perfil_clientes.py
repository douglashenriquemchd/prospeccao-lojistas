"""Le a lista de clientes atuais e descreve o perfil deles, para propor o perfil de busca da empresa.

Uso:
  python3 pipeline/perfil_clientes.py <clientes.csv> --saida <pasta> [--cache <cache.json>] [--max-consultas 400]

Entrada: CSV (ou planilha salva como CSV) com uma coluna de CNPJ; nome, cidade, telefone e
instagram sao opcionais. A coluna de CNPJ e achada sozinha (a que mais tem 14 digitos validos).

Para cada CNPJ consulta a BrasilAPI (base da Receita), com 1,1 s entre consultas e cache em disco,
e devolve em <pasta>:
  - perfil_clientes.md     : relatorio em portugues (atividades, porte, tempo, regioes, palavras do nome,
                             quanto o perfil atual acharia desses clientes e a proposta de ajuste)
  - perfil_clientes.json   : os mesmos numeros, para o escritorio
  - clientes_carga.sql     : carga da tabela clientes_<empresa> (tira os clientes do funil), com a origem

A proposta NUNCA muda o perfil sozinha: mudar criterio = aprovacao humana (CLAUDE.md).
Os dados dos clientes nao vao para o git (LGPD): use uma pasta fora do repositorio.
"""
import argparse
import collections
import csv
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import perfil  # noqa: E402
from comum import normalizar_texto, normalizar_telefone, cnpj_digitos_validos  # noqa: E402
import potencial  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
PAUSA = 1.1
VAZIAS = {"de", "da", "do", "das", "dos", "e", "a", "o", "ltda", "me", "epp", "eireli", "sa", "s", "comercio",
          "loja", "lojas", "store", "the", "by", "&", "cia", "filial", "matriz"}


def cnaes():
    return json.load(open(RAIZ / "config" / "cnaes.json", encoding="utf-8"))["cnaes"]


def ler_clientes(caminho):
    texto = Path(caminho).read_bytes()
    try:
        texto = texto.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = texto.decode("latin-1")
    sep = max(";,\t", key=lambda c: texto[:5000].count(c))
    linhas = list(csv.reader(texto.splitlines(), delimiter=sep))
    if not linhas:
        return [], 0, 0
    cab = [normalizar_texto(c) for c in linhas[0]]

    def so_digitos(v):
        return re.sub(r"\D", "", v or "")

    def tem_cnpj(v):
        d = so_digitos(v).zfill(14) if 11 < len(so_digitos(v)) <= 14 else ""
        return bool(d) and cnpj_digitos_validos(d)

    corpo = linhas[1:] if not any(tem_cnpj(c) for c in linhas[0]) else linhas
    if corpo is linhas:
        cab = [f"col{i}" for i in range(len(linhas[0]))]
    ncol = max(len(r) for r in corpo)
    contagem = [sum(1 for r in corpo if i < len(r) and tem_cnpj(r[i])) for i in range(ncol)]
    icnpj = max(range(ncol), key=lambda i: contagem[i])

    def achar(*nomes):
        for i, c in enumerate(cab):
            if any(n in c for n in nomes):
                return i
        return None

    inome, icid = achar("fantasia", "nome", "cliente", "razao"), achar("cidade", "municipio")
    itel, iig = achar("telefone", "celular", "whats", "fone"), achar("instagram")
    clientes, vistos = [], set()
    for r in corpo:
        v = r[icnpj] if icnpj < len(r) else ""
        if not tem_cnpj(v):
            continue
        c = so_digitos(v).zfill(14)
        if c in vistos:
            continue
        vistos.add(c)
        pega = (lambda i: (r[i].strip() if i is not None and i < len(r) else "") or None)
        clientes.append({"cnpj": c, "nome": pega(inome), "cidade": pega(icid), "telefone": pega(itel),
                         "instagram": pega(iig)})
    return clientes, contagem[icnpj], len(corpo)


def consultar(cnpj):
    req = urllib.request.Request(f"https://brasilapi.com.br/api/cnpj/v1/{cnpj}",
                                 headers={"User-Agent": "prospeccao-lojistas/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"_erro": e.code}


def enriquecer(clientes, cache_path, maximo):
    cache = json.load(open(cache_path, encoding="utf-8")) if cache_path and Path(cache_path).exists() else {}
    feitas = 0
    for c in clientes:
        if c["cnpj"] in cache:
            continue
        if feitas >= maximo:
            break
        cache[c["cnpj"]] = consultar(c["cnpj"])
        feitas += 1
        if cache_path and feitas % 20 == 0:
            json.dump(cache, open(cache_path, "w", encoding="utf-8"), ensure_ascii=False)
        time.sleep(PAUSA)
    if cache_path:
        json.dump(cache, open(cache_path, "w", encoding="utf-8"), ensure_ascii=False)
    return cache, feitas


def palavras(nome):
    return [p for p in re.findall(r"[a-z]+", normalizar_texto(nome or "")) if len(p) > 2 and p not in VAZIAS]


def analisar(clientes, dados, hoje=None):
    hoje = hoje or date.today()
    pf = perfil.atual()
    alvo = set(pf["receita"]["cnaes_alvo"])
    concorrentes = set(pf["receita"]["cnaes_concorrentes"])
    chaves = [normalizar_texto(p) for p in pf["receita"]["palavras_nome"]]
    rx_nome = re.compile(pf["textos"]["regex_produto_no_nome"], re.I)
    tab = cnaes()
    ok = [(c, dados[c["cnpj"]]) for c in clientes if c["cnpj"] in dados and "_erro" not in dados[c["cnpj"]]]
    n = len(ok) or 1
    princ, secund, uf, mun, porte, idade, situ = (collections.Counter() for _ in range(7))
    pal_nome = collections.Counter()
    cobre = {"cnae_alvo": 0, "cnae_secundario_alvo": 0, "palavra_no_nome": 0, "filtro_atual": 0,
             "com_cnae_concorrente": 0, "ativos": 0}
    fora = []
    for c, d in ok:
        cp = str(d.get("cnae_fiscal") or "").zfill(7)
        sec = {str(s.get("codigo")).zfill(7) for s in d.get("cnaes_secundarios") or [] if s.get("codigo")}
        princ[cp] += 1
        for s in sec:
            secund[s] += 1
        uf[d.get("uf") or "?"] += 1
        mun[f"{d.get('municipio') or '?'}/{d.get('uf') or '?'}"] += 1
        porte[potencial.porte_de(d) or "sem dado"] += 1
        ab = d.get("data_inicio_atividade")
        anos = (hoje - date.fromisoformat(ab)).days // 365 if ab else None
        idade["sem dado" if anos is None else "ate 2 anos" if anos < 2 else "2 a 5 anos" if anos < 5
              else "5 a 10 anos" if anos < 10 else "10 anos ou mais"] += 1
        situ[d.get("descricao_situacao_cadastral") or "?"] += 1
        nome = " ".join(x for x in (d.get("nome_fantasia"), d.get("razao_social")) if x)
        # palavras so do nome fantasia: a razao social de MEI e o nome da pessoa (ruido e dado pessoal)
        pal_nome.update(set(palavras(d.get("nome_fantasia") or c.get("nome") or "")))
        a = cp in alvo
        b = bool(sec & alvo)
        k = any(ch in normalizar_texto(nome).upper() for ch in [x.upper() for x in chaves]) or bool(rx_nome.search(nome))
        cobre["cnae_alvo"] += a
        cobre["cnae_secundario_alvo"] += (b and not a)
        cobre["palavra_no_nome"] += k
        cobre["filtro_atual"] += (a or k)
        cobre["com_cnae_concorrente"] += bool(({cp} | sec) & concorrentes)
        cobre["ativos"] += (d.get("descricao_situacao_cadastral") or "").upper() == "ATIVA"
        if not (a or k):
            fora.append({"cnpj": c["cnpj"], "cnae": cp, "atividade": tab.get(cp, "?")})

    def tabela(cont, rotulo=None, k=12):
        return [{"codigo": x, "descricao": (rotulo or {}).get(x), "clientes": q, "pct": round(100 * q / n, 1)}
                for x, q in cont.most_common(k)]

    # Proposta: atividade principal com 5%+ dos clientes que o perfil ainda nao busca;
    # palavras do nome em 5%+ dos clientes (sem as genericas do perfil).
    genericas = set(pf["textos"]["palavras_genericas_nome"])
    minimo = max(3, round(0.05 * n))
    prop_cnae = [t for t in tabela(princ, tab, 30) if t["codigo"] not in alvo and t["codigo"] not in concorrentes
                 and t["clientes"] >= minimo]
    sec_pct = round(100 * cobre["cnae_secundario_alvo"] / n, 1)
    prop_pal = [{"palavra": p, "clientes": q, "pct": round(100 * q / n, 1)} for p, q in pal_nome.most_common(40)
                if q >= minimo and p not in genericas
                and not any(normalizar_texto(ch) in p for ch in chaves)][:15]
    return {
        "empresa": pf["empresa"]["slug"], "gerado_em": hoje.isoformat(),
        "clientes_lidos": len(clientes), "com_dados_da_receita": len(ok),
        "sem_dados": [c["cnpj"] for c in clientes if c["cnpj"] in dados and "_erro" in dados[c["cnpj"]]],
        "nao_consultados": sum(1 for c in clientes if c["cnpj"] not in dados),
        "atividade_principal": tabela(princ, tab), "atividade_secundaria": tabela(secund, tab),
        "uf": tabela(uf), "municipio": tabela(mun, k=15), "porte": tabela(porte), "tempo_de_empresa": tabela(idade),
        "situacao": tabela(situ), "palavras_no_nome": tabela(pal_nome, k=25),
        "cobertura_do_perfil_atual": {k: {"clientes": v, "pct": round(100 * v / n, 1)} for k, v in cobre.items()},
        "fora_do_filtro_atual": fora[:50],
        "proposta": {"cnaes_alvo_novos": prop_cnae, "palavras_nome_novas": prop_pal,
                     "incluir_cnae_alvo_secundario": sec_pct >= 15, "pct_cnae_alvo_so_secundario": sec_pct,
                     "minimo_de_clientes": minimo,
                     "_regra": "Sugestao apenas. Entra no perfil so com aprovacao do humano (nova versao do perfil)."},
    }


def relatorio(r):
    c = r["cobertura_do_perfil_atual"]
    L = [f"# Perfil dos clientes atuais ({r['empresa']}, {r['gerado_em']})", "",
         f"{r['clientes_lidos']} CNPJs lidos, {r['com_dados_da_receita']} com dados da Receita"
         + (f", {len(r['sem_dados'])} nao encontrados" if r["sem_dados"] else "")
         + (f", {r['nao_consultados']} ainda nao consultados (limite do dia)" if r["nao_consultados"] else "") + ".", "",
         "## O perfil atual acharia esses clientes?", "",
         f"- Atividade principal igual a buscada: {c['cnae_alvo']['pct']}%",
         f"- Atividade buscada so como secundaria: {c['cnae_secundario_alvo']['pct']}%",
         f"- Palavra do produto no nome: {c['palavra_no_nome']['pct']}%",
         f"- **Filtro atual (atividade ou palavra): {c['filtro_atual']['pct']}%**",
         f"- Tem atividade de atacado/confeccao (o filtro trata como concorrente): {c['com_cnae_concorrente']['pct']}%",
         f"- CNPJ ativo hoje: {c['ativos']['pct']}%", ""]

    def bloco(titulo, linhas, desc=True):
        L.extend([f"## {titulo}", ""])
        for t in linhas:
            L.append(f"- {t['codigo']}" + (f" {t['descricao']}" if desc and t.get("descricao") else "")
                     + f": {t['clientes']} ({t['pct']}%)")
        L.append("")

    bloco("Atividade principal (CNAE)", r["atividade_principal"])
    bloco("Atividades secundarias mais comuns", r["atividade_secundaria"][:8])
    bloco("Porte declarado", r["porte"], False)
    bloco("Tempo de empresa", r["tempo_de_empresa"], False)
    bloco("Estados", r["uf"], False)
    bloco("Cidades", r["municipio"][:10], False)
    bloco("Palavras mais comuns no nome", r["palavras_no_nome"][:15], False)
    p = r["proposta"]
    L.extend(["## Proposta de ajuste do perfil (precisa da sua aprovacao)", ""])
    if p["cnaes_alvo_novos"]:
        L.append("Atividades para incluir na busca:")
        L.extend(f"- {t['codigo']} {t['descricao']} ({t['pct']}% dos clientes)" for t in p["cnaes_alvo_novos"])
    if p["palavras_nome_novas"]:
        L.append("Palavras para pontuar no nome:")
        L.extend(f"- {t['palavra']} ({t['pct']}% dos clientes)" for t in p["palavras_nome_novas"])
    if p["incluir_cnae_alvo_secundario"]:
        L.append(f"Buscar tambem lojas que tem a atividade buscada so como secundaria: {p['pct_cnae_alvo_so_secundario']}% "
                 "dos clientes estao nesse caso e hoje o Cacador nao os pega pela atividade.")
    L.append(f"(Cada sugestao precisa aparecer em pelo menos {p['minimo_de_clientes']} clientes.)")
    if not (p["cnaes_alvo_novos"] or p["palavras_nome_novas"] or p["incluir_cnae_alvo_secundario"]):
        L.append("Nada a propor: o perfil atual ja cobre o padrao dos clientes.")
    return "\n".join(L) + "\n"


def sql_carga(clientes, dados, empresa_id=1):
    def q(v):
        return "null" if v in (None, "") else "'" + str(v).replace("'", "''") + "'"
    vals = []
    for c in clientes:
        d = dados.get(c["cnpj"]) or {}
        nome = c["nome"] or d.get("nome_fantasia") or d.get("razao_social")
        cid = c["cidade"] or d.get("municipio")
        tel = normalizar_telefone(c["telefone"]) if c["telefone"] else None
        ig = (c["instagram"] or "").strip().lstrip("@").lower() or None
        situ = "ativo" if (d.get("descricao_situacao_cadastral") or "ATIVA").upper() == "ATIVA" else "cnpj_inativo"
        vals.append(f"({empresa_id},{q(c['cnpj'])},{q(nome)},{q(normalizar_texto(nome or ''))},{q(cid)},"
                    f"{q(normalizar_texto(cid or ''))},{q(tel)},{q(ig)},{q(situ)},"
                    f"'lista de clientes ativos enviada pelo humano em {date.today().isoformat()}')")
    if not vals:
        return "-- nenhum cliente\n"
    return ("begin;\nset local pipeline.etapa = 'perfil_clientes';\n"
            "insert into clientes_anna_kock (empresa_id, cnpj, nome, nome_normalizado, cidade, cidade_normalizada, "
            "telefone, instagram, situacao, origem)\nselect * from (values\n" + ",\n".join(vals) +
            "\n) v(empresa_id, cnpj, nome, nome_normalizado, cidade, cidade_normalizada, telefone, instagram, situacao, origem)\n"
            "where not exists (select 1 from clientes_anna_kock k where k.cnpj = v.cnpj and k.empresa_id = v.empresa_id);\n"
            "commit;\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clientes")
    ap.add_argument("--saida", required=True)
    ap.add_argument("--cache")
    ap.add_argument("--max-consultas", type=int, default=400)
    a = ap.parse_args()
    out = Path(a.saida)
    out.mkdir(parents=True, exist_ok=True)
    clientes, validos, linhas = ler_clientes(a.clientes)
    print(f"{len(clientes)} CNPJs unicos em {linhas} linhas")
    dados, feitas = enriquecer(clientes, a.cache or str(out / "cache_brasilapi.json"), a.max_consultas)
    r = analisar(clientes, dados)
    r["consultas_brasilapi"] = feitas
    json.dump(r, open(out / "perfil_clientes.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    (out / "perfil_clientes.md").write_text(relatorio(r), encoding="utf-8")
    (out / "clientes_carga.sql").write_text(sql_carga(clientes, dados), encoding="utf-8")
    print(f"{feitas} consultas a BrasilAPI; relatorio em {out / 'perfil_clientes.md'}")


if __name__ == "__main__":
    main()
