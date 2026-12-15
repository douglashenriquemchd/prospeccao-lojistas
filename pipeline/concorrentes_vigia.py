"""Etapa 8 - Analista de concorrentes: vigia diaria dos posts das marcas.

Le so os posts NOVOS de cada marca (1 consulta por marca), tira das legendas os @ citados
(lojas parceiras, revendedoras) e le o perfil publico de cada @ novo para o agente classificar.
Tudo pela API oficial, via pipeline/meta_api.py (mesmo orcamento e freios do Analista de redes).

Uso:
  1) python3 pipeline/concorrentes_vigia.py coletar <estado.json> <saida.json> [--max-perfis N]
     estado.json vem do banco (consulta em .claude/agents/analista-concorrentes.md):
       {"marcas": [linhas de marcas_vigia], "conhecidos": [handles ja vistos]}
  2) O agente le saida.json e escreve classificacao.json:
       [{"handle": "...", "classificacao": "loja|loja_da_marca|nao_loja|outra_marca|a verificar",
         "nome": "Nome da loja", "cidade": "...", "uf": "SC", "motivo": "trecho da bio que justifica"}]
     So vira "loja" quem e loja fisica ou online de varejo com cidade identificada na bio/posts.
  3) python3 pipeline/concorrentes_vigia.py sql <saida.json> <classificacao.json> <saida.sql>
     Grava marcas_vigia (leitura, ultimo post), citacoes_concorrentes e, para cada loja com cidade,
     um lead novo (status bruto, origem "concorrente:<marca>") com o Instagram como canal.
     O lead segue o funil normal: CNPJ, Localizador, Analista de redes, WhatsApp.
Nunca envia mensagem. A mensagem ao lojista nunca cita o concorrente.
"""
import json, re, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import meta_api
from comum import normalizar_texto
from sql import Lote, q

RAIZ = Path(__file__).resolve().parent.parent
CONC = json.loads((RAIZ / "config/concorrentes.json").read_text(encoding="utf-8"))
ARROBA = re.compile(r"(?<![\w.@/])@([A-Za-z0-9_](?:[A-Za-z0-9_.]{1,28}[A-Za-z0-9_])?)")
CAMPOS_MARCA = "username,followers_count,media_count,media.limit(25){caption,permalink,timestamp}"
CAMPOS_PERFIL = "username,name,biography,website,followers_count,media_count,media.limit(6){caption,permalink,timestamp}"
SINAL_LOJA = re.compile(r"\bloja|boutique|multimarca|store|moda|lingerie|pijama|sleep|intima|praia|endere|rua |av\.|📍|whats|entrega|envio", re.I)
SINAL_NAO = re.compile(r"fot[oó]graf|model[oa]\b|influenc|maquiad|ag[eê]ncia|criador|criadora|blogueir|ugc|atriz|ator\b|personal|dj\b", re.I)
INTERVALO = {"diario": timedelta(hours=20), "semanal": timedelta(days=6, hours=12)}


def _dt(s):
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    if re.search(r"[+-]\d{4}$", s):
        s = s[:-2] + ":" + s[-2:]
    return datetime.fromisoformat(s)


def handles_excluidos():
    ex = set()
    for m in CONC.get("marcas", []) + CONC.get("marcas_proprias", []):
        for k in ("instagram", "instagram_atacado"):
            if m.get(k):
                ex.add(m[k].lower().lstrip("@"))
    return ex | {"annakocksleepwear", "annakock"}


def coletar(estado_arq, saida, max_perfis=None):
    est = json.load(open(estado_arq, encoding="utf-8"))
    conhecidos = {h.lower() for h in est.get("conhecidos") or []}
    excl = handles_excluidos()
    agora = datetime.now(timezone.utc)
    out = {"lido_em": agora.isoformat(), "marcas": [], "perfis": {}, "consultas": 0, "parado": None}
    novos = {}
    for m in est.get("marcas") or []:
        ritmo, ult = m.get("ritmo", "diario"), _dt(m.get("ultima_leitura_em"))
        if ritmo == "pausado" or (ult and agora - ult < INTERVALO.get(ritmo, INTERVALO["diario"])):
            continue
        reg = {"instagram": m["instagram"], "lida": False, "posts_novos": 0, "citacoes": []}
        out["marcas"].append(reg)
        try:
            perfil, erro = meta_api.business_discovery(m["instagram"], CAMPOS_MARCA)
            out["consultas"] += 1
        except meta_api.LimiteAPI as e:
            out["parado"] = str(e); reg["erro"] = "nao consultado: limite"; break
        if not perfil:
            reg["erro"] = erro or "perfil nao encontrado"; continue
        reg["lida"] = True
        corte = _dt(m.get("ultimo_post_em"))
        posts = [p for p in (perfil.get("media") or {}).get("data", []) if not corte or _dt(p["timestamp"]) > corte]
        reg["posts_novos"] = len(posts)
        reg["ultimo_post_em"] = max([p["timestamp"] for p in (perfil.get("media") or {}).get("data", [])] or [None], key=lambda x: x or "")
        for p in posts:
            cap = p.get("caption") or ""
            for h in {x.lower().rstrip(".") for x in ARROBA.findall(cap)}:
                if h in excl or h == m["instagram"].lower():
                    continue
                i = cap.lower().find("@" + h)
                trecho = cap[max(0, i - 90): i + len(h) + 90].replace("\n", " ").strip()
                reg["citacoes"].append({"handle": h, "trecho": trecho, "link": p.get("permalink"), "post_em": p.get("timestamp")})
                if h not in conhecidos:
                    novos.setdefault(h, m["instagram"])
    limite = max_perfis if max_perfis is not None else 10 ** 6
    for h in list(novos)[:limite]:
        if out["parado"]:
            break
        try:
            p, erro = meta_api.business_discovery(h, CAMPOS_PERFIL)
            out["consultas"] += 1
        except meta_api.LimiteAPI as e:
            out["parado"] = str(e); break
        if not p:
            out["perfis"][h] = {"erro": erro or "nao encontrado ou conta pessoal"}; continue
        txt = " ".join([p.get("name") or "", p.get("biography") or ""] + [x.get("caption") or "" for x in (p.get("media") or {}).get("data", [])][:3])
        p["sinais_loja"] = sorted({s.group(0).lower() for s in SINAL_LOJA.finditer(txt)})
        p["sinais_nao_loja"] = sorted({s.group(0).lower() for s in SINAL_NAO.finditer(txt)})
        p["citada_por"] = novos[h]
        out["perfis"][h] = p
    out["perfis_pendentes"] = [h for h in novos if h not in out["perfis"]]
    json.dump(out, open(saida, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    cit = sum(len(r["citacoes"]) for r in out["marcas"])
    print(f"{len(out['marcas'])} marcas lidas agora, {sum(r['posts_novos'] for r in out['marcas'])} posts novos, "
          f"{cit} citacoes, {len(novos)} @ novos, {len(out['perfis'])} perfis lidos, {out['consultas']} consultas"
          + (f" | PARADO: {out['parado']}" if out["parado"] else ""))


def gerar_sql(saida_arq, class_arq, destino):
    s = json.load(open(saida_arq, encoding="utf-8"))
    cl = {c["handle"].lower(): c for c in (json.load(open(class_arq, encoding="utf-8")) if class_arq != "-" else [])}
    hoje = s["lido_em"][:10]
    L = Lote("analista_concorrentes")
    marca_de = {r["instagram"]: r for r in s["marcas"]}
    nomes = {m.get("instagram"): m["nome"] for m in CONC.get("marcas", []) if m.get("instagram")}
    resumo = {"marcas_lidas": 0, "posts_novos": 0, "citacoes": 0, "lojas_novas": 0, "a_verificar": 0, "mensagens_enviadas": 0}
    for r in s["marcas"]:
        if not r["lida"]:
            continue
        resumo["marcas_lidas"] += 1; resumo["posts_novos"] += r["posts_novos"]
        L.add(f"update marcas_vigia set ultima_leitura_em = now(), leituras = leituras + 1, "
              f"ultimo_post_em = greatest(coalesce(ultimo_post_em, {q(r.get('ultimo_post_em'))}::timestamptz), {q(r.get('ultimo_post_em'))}::timestamptz), "
              f"citacoes = citacoes + {len(r['citacoes'])} where instagram = {q(r['instagram'])}")
        for c in r["citacoes"]:
            k = cl.get(c["handle"], {})
            classe = k.get("classificacao", "a verificar")
            resumo["citacoes"] += 1
            L.add("insert into citacoes_concorrentes (marca_instagram, handle, trecho, link, post_em, classificacao, cidade, uf, motivo) values "
                  f"({q(r['instagram'])}, {q(c['handle'])}, {q(c['trecho'][:400])}, {q(c['link'])}, {q(c['post_em'])}, {q(classe)}, "
                  f"{q(k.get('cidade'))}, {q(k.get('uf'))}, {q(k.get('motivo'))}) on conflict (marca_instagram, handle, link) do nothing")
    # cada @ classificado: atualiza todas as citacoes dele e, se for loja com cidade, cria o lead
    for h, k in cl.items():
        classe = k.get("classificacao", "a verificar")
        L.add(f"update citacoes_concorrentes set classificacao = {q(classe)}, cidade = {q(k.get('cidade'))}, uf = {q(k.get('uf'))}, "
              f"motivo = {q(k.get('motivo'))} where handle = {q(h)} and classificacao = 'a verificar'")
        if classe == "a verificar":
            resumo["a_verificar"] += 1
        if classe != "loja" or not k.get("cidade"):
            continue
        p = s["perfis"].get(h, {})
        marca_ig = p.get("citada_por") or next((r["instagram"] for r in s["marcas"] for c in r["citacoes"] if c["handle"] == h), "")
        marca = nomes.get(marca_ig, marca_ig)
        nome = k.get("nome") or p.get("name") or h
        origem = f"concorrente:{marca} (post do @{marca_ig} citando @{h}, lido em {hoje})"
        ja = f"(select l.id from leads l join canais c on c.lead_id = l.id where c.tipo = 'instagram' and lower(c.valor) = {q('@' + h)} limit 1)"
        L.add("insert into leads (nome, nome_normalizado, cidade, cidade_normalizada, uf, status, proxima_acao, origem_registro, observacao) "
              f"select {q(nome)}, {q(normalizar_texto(nome))}, {q(k['cidade'])}, {q(normalizar_texto(k['cidade']))}, {q(k.get('uf'))}, 'bruto', "
              f"'Achar o CNPJ (loja citada por concorrente)', {q(origem)}, {q('Ja compra pijama no atacado: citada pela marca ' + marca + '. Nunca citar o concorrente na mensagem.')} "
              f"where {ja} is null and not exists (select 1 from opt_out o where o.tipo = 'nome_cidade' and o.valor = {q(normalizar_texto(nome) + '|' + normalizar_texto(k['cidade']))}) "
              "on conflict (nome_normalizado, cidade_normalizada) do nothing")
        ref = f"(select id from leads where nome_normalizado = {q(normalizar_texto(nome))} and cidade_normalizada = {q(normalizar_texto(k['cidade']))})"
        fonte = f"Instagram Graph API (Business Discovery), @{h}, lido em {hoje}"
        L.add("insert into canais (lead_id, tipo, valor, origem, verificado) "
              f"select {ref}, 'instagram', {q('@' + h)}, {q(fonte)}, 'confirmado' where {ref} is not null on conflict (lead_id, tipo, valor) do nothing")
        L.add("insert into evidencias (lead_id, etapa, campo, valor, fonte) "
              f"select {ref}, 'analista_concorrentes', 'origem_concorrente', {q(k.get('motivo') or '')}, {q(origem)} where {ref} is not null")
        L.add(f"update citacoes_concorrentes set lead_id = {ref} where handle = {q(h)} and lead_id is null")
        L.add(f"update marcas_vigia set lojas_encontradas = lojas_encontradas + 1 where instagram = {q(marca_ig)}")
        resumo["lojas_novas"] += 1
    resumo["consultas_meta"] = s.get("consultas", 0)
    L.execucao(None, resumo, consumo={"meta_graph": s.get("consultas", 0)})
    L.salvar(destino)
    print(json.dumps(resumo, ensure_ascii=False))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "coletar":
        mp = int(a[a.index("--max-perfis") + 1]) if "--max-perfis" in a else None
        coletar(a[1], a[2], mp)
    elif a and a[0] == "sql":
        gerar_sql(a[1], a[2], a[3])
    else:
        print(__doc__)
