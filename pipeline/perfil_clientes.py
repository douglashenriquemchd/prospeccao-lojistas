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
    iend, inum, ibai = achar("endereco", "logradouro", "rua"), achar("numero", "num"), achar("bairro")
    icep, iuf = achar("cep"), achar("uf", "estado")
    iult = achar("ultima compra", "ultimo pedido", "ult compra", "ultima venda", "data ultima", "ultimo faturamento")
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
                         "instagram": pega(iig), "endereco": pega(iend), "numero": pega(inum), "bairro": pega(ibai),
                         "cep": so_digitos(pega(icep) or "") or None, "uf": pega(iuf), "ultima_compra": data(pega(iult))})
    return clientes, contagem[icnpj], len(corpo)


def data(v):
    """dd/mm/aaaa, dd/mm/aa, aaaa-mm-dd (com ou sem hora) -> 'aaaa-mm-dd' ou None."""
    if not v:
        return None
    v = v.strip().split(" ")[0].split("T")[0]
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", v) or None
    if m:
        a, mes, d = m.groups()
    else:
        m = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})$", v)
        if not m:
            return None
        d, mes, a = m.groups()
        a = ("20" + a) if len(a) == 2 else a
    try:
        return date(int(a), int(mes), int(d)).isoformat()
    except ValueError:
        return None


def endereco_cliente(c, d):
    """Endereco do relatorio; o que faltar vem da Receita (BrasilAPI)."""
    rua = c.get("endereco") or " ".join(x for x in (d.get("descricao_tipo_de_logradouro"), d.get("logradouro")) if x)
    num = c.get("numero") or (d.get("numero") if not c.get("endereco") else None)
    bairro = c.get("bairro") or d.get("bairro")
    cidade = c.get("cidade") or d.get("municipio")
    uf = c.get("uf") or d.get("uf")
    cep = c.get("cep") or re.sub(r"\D", "", str(d.get("cep") or "")) or None
    rua_num = ", ".join(x for x in (rua, num) if x)
    texto = ", ".join(x for x in (rua_num, bairro, f"{cidade} - {uf}" if cidade and uf else cidade, cep) if x)
    return {"endereco": rua_num or None, "bairro": bairro, "cidade": cidade, "uf": uf, "cep": cep, "texto": texto}


def geolocalizar(clientes, dados, cache_path):
    """Coordenada de cada cliente (Google, cota de geocodificacao; cache em disco: 1 busca por cliente, uma vez)."""
    import places_api
    cache = json.load(open(cache_path, encoding="utf-8")) if Path(cache_path).exists() else {}
    feitas = 0
    for c in clientes:
        e = endereco_cliente(c, dados.get(c["cnpj"]) or {})
        c["_end"] = e
        if c["cnpj"] in cache or not e["texto"]:
            continue
        try:
            cache[c["cnpj"]] = places_api.geocodificar(e["texto"]) or {"nao_achou": e["texto"]}
            feitas += 1
        except places_api.LimitePlaces as err:
            print("geocodificacao parou:", err)
            break
        json.dump(cache, open(cache_path, "w", encoding="utf-8"), ensure_ascii=False)
        time.sleep(0.2)
    for c in clientes:
        g = cache.get(c["cnpj"]) or {}
        if g.get("lat") is not None:
            c["_geo"] = g
    return feitas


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
    """Carga/atualizacao de clientes_<empresa>: insere os novos e atualiza endereco, coordenada e ultima compra
    dos que ja existem (reimportar o relatorio todo mes e seguro)."""
    def q(v):
        if v is None or v == "":
            return "null"
        if isinstance(v, (int, float)):
            return str(v)
        return "'" + str(v).replace("'", "''") + "'"
    vals = []
    for c in clientes:
        d = dados.get(c["cnpj"]) or {}
        e = c.get("_end") or endereco_cliente(c, d)
        g = c.get("_geo") or {}
        nome = c["nome"] or d.get("nome_fantasia") or d.get("razao_social")
        cid = e["cidade"]
        tel = normalizar_telefone(c["telefone"]) if c["telefone"] else None
        ig = (c["instagram"] or "").strip().lstrip("@").lower() or None
        situ = "ativo" if (d.get("descricao_situacao_cadastral") or "ATIVA").upper() == "ATIVA" else "cnpj_inativo"
        fonte = ("google places (geocodificacao): " + g.get("endereco_google", ""))[:200] if g else None
        vals.append(f"({empresa_id},{q(c['cnpj'])},{q(nome)},{q(normalizar_texto(nome or ''))},{q(cid)},"
                    f"{q(normalizar_texto(cid or ''))},{q(tel)},{q(ig)},{q(situ)},{q(c.get('ultima_compra'))}::date,"
                    f"{q(e['endereco'])},{q(e['bairro'])},{q(e['cep'])},{q(e['uf'])},{q(g.get('lat'))}::float8,"
                    f"{q(g.get('lng'))}::float8,{q(g.get('precisao'))},{q(fonte)},"
                    f"'relatorio de clientes enviado pelo humano em {date.today().isoformat()}')")
    if not vals:
        return "-- nenhum cliente\n"
    cols = ("empresa_id, cnpj, nome, nome_normalizado, cidade, cidade_normalizada, telefone, instagram, situacao, "
            "ultima_compra, endereco, bairro, cep, uf, lat, lng, geo_precisao, geo_fonte, origem")
    return ("begin;\nset local pipeline.etapa = 'perfil_clientes';\n"
            f"create temp table _cli on commit drop as select * from (values\n" + ",\n".join(vals) + f"\n) v({cols});\n"
            "update clientes_anna_kock k set nome = coalesce(v.nome, k.nome), cidade = coalesce(v.cidade, k.cidade), "
            "situacao = v.situacao, ultima_compra = coalesce(v.ultima_compra, k.ultima_compra), "
            "endereco = coalesce(v.endereco, k.endereco), bairro = coalesce(v.bairro, k.bairro), cep = coalesce(v.cep, k.cep), "
            "uf = coalesce(v.uf, k.uf), lat = coalesce(v.lat, k.lat), lng = coalesce(v.lng, k.lng), "
            "geo_precisao = coalesce(v.geo_precisao, k.geo_precisao), geo_fonte = coalesce(v.geo_fonte, k.geo_fonte), "
            "geo_em = case when v.lat is not null then now() else k.geo_em end\n"
            "  from _cli v where k.cnpj = v.cnpj and k.empresa_id = v.empresa_id;\n"
            f"insert into clientes_anna_kock ({cols}, geo_em)\nselect {cols}, case when lat is not null then now() end from _cli v\n"
            "where not exists (select 1 from clientes_anna_kock k where k.cnpj = v.cnpj and k.empresa_id = v.empresa_id);\n"
            "commit;\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clientes")
    ap.add_argument("--saida", required=True)
    ap.add_argument("--cache")
    ap.add_argument("--max-consultas", type=int, default=400)
    ap.add_argument("--geo", action="store_true", help="coordenada de cada cliente para o mapa (cota de geocodificacao)")
    a = ap.parse_args()
    out = Path(a.saida)
    out.mkdir(parents=True, exist_ok=True)
    clientes, validos, linhas = ler_clientes(a.clientes)
    print(f"{len(clientes)} CNPJs unicos em {linhas} linhas")
    dados, feitas = enriquecer(clientes, a.cache or str(out / "cache_brasilapi.json"), a.max_consultas)
    r = analisar(clientes, dados)
    r["consultas_brasilapi"] = feitas
    if a.geo:
        r["geocodificacoes"] = geolocalizar(clientes, dados, str(out / "cache_geo.json"))
        r["com_coordenada"] = sum(1 for c in clientes if c.get("_geo"))
        print(f"{r['geocodificacoes']} geocodificacoes; {r['com_coordenada']} de {len(clientes)} clientes no mapa")
    hoje = date.today()
    lim = date(hoje.year - 1, hoje.month, min(hoje.day, 28)).isoformat()
    r["ultima_compra"] = {"com_data": sum(1 for c in clientes if c.get("ultima_compra")),
                          "ativos_12_meses": sum(1 for c in clientes if c.get("ultima_compra") and c["ultima_compra"] >= lim),
                          "sem_compra_12_meses": sum(1 for c in clientes if c.get("ultima_compra") and c["ultima_compra"] < lim)}
    json.dump(r, open(out / "perfil_clientes.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    (out / "perfil_clientes.md").write_text(relatorio(r), encoding="utf-8")
    (out / "clientes_carga.sql").write_text(sql_carga(clientes, dados), encoding="utf-8")
    print(f"{feitas} consultas a BrasilAPI; relatorio em {out / 'perfil_clientes.md'}")


if __name__ == "__main__":
    main()
