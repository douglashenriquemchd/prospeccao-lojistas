"""Etapa 3 - Analista de redes: fichas para analise e calculo da nota de fit.

Duas fases (a analise do texto e feita pelo agente de IA; o calculo e fixo e auditavel):

  1) python3 pipeline/3_redes.py fichas <coleta.json> <fichas.json>
     coleta.json e a saida do redes_coletar.py. Gera uma ficha curta por loja: bio, site,
     ultimos posts (data + legenda), marcas de terceiros citadas, alertas (cidade, inatividade,
     sinais de atacado). O agente le as fichas e preenche, para cada loja, um bloco "respostas":
       {"cnpj": "...", "vende_pijama": "sim|provavel|nao|a verificar",
        "multimarca": "sim|provavel|nao|a verificar", "marca_propria": "sim|provavel|nao|a verificar",
        "segmento_lingerie_ou_praia": true|false, "vende_atacado": true|false,
        "evidencias": ["trecho + link do post", ...]}

  2) python3 pipeline/3_redes.py nota <respostas.json> <fichas.json> <saida.sql> [--lote LOTE]
     Aplica a rubrica de config/icp.json e grava o SQL: nota, status (qualificado / a verificar /
     descartado com motivo), canal Instagram e evidencias com o link de cada post.
"""
import json, re, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sql import Lote

RAIZ = Path(__file__).resolve().parent.parent
ICP = json.loads((RAIZ / "config/icp.json").read_text(encoding="utf-8"))
RUB, CORTE = ICP["rubrica_fit"], ICP["corte"]
ATACADO = re.compile(r"\batacad|pre[cç]o de atacado|venda no atacado|revend[ae]|pedido m[ií]nimo|seja revendedor", re.I)
# Termos de roupa de dormir (revisado 15/12, caso Outlet Lingerie: os posts falavam de pijama e a ficha ficou "a verificar").
PIJAMA = re.compile(r"pijam|camisol|baby ?doll|short ?doll|sleep ?wear|home ?wear|roupa de dormir|roupas de dormir|hora de dormir|\brobe\b|\brobes\b|loungewear", re.I)
FONTE_IG = "Instagram Graph API (Business Discovery), {h}, lido em {d}"


def dias_desde(ts):
    try:
        return (datetime.now(timezone.utc) - datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)).days
    except (TypeError, ValueError):
        return None


def fichas(coleta, saida):
    out = []
    for loja in json.load(open(coleta, encoding="utf-8")):
        ig = loja.get("instagram")
        f = {"cnpj": loja.get("cnpj"), "lead_id": loja.get("lead_id"), "nome": loja["nome"], "bairro": loja.get("bairro")}
        if not ig:
            f["instagram"] = None
            f["tentativas"] = [t["handle"] + ": " + t["resultado"] for t in loja.get("tentativas", [])]
            out.append(f); continue
        posts = (ig.get("media") or {}).get("data", [])
        textos = [ig.get("biography") or ""] + [p.get("caption") or "" for p in posts]
        alertas = []
        if ig.get("alerta"): alertas.append(ig["alerta"])
        ult = dias_desde(posts[0]["timestamp"]) if posts else None
        if ult is None or ult > 180: alertas.append(f"sem post recente ({'nenhum' if ult is None else str(ult) + ' dias'})")
        if any(ATACADO.search(t) for t in textos): alertas.append("fala em atacado/revenda: pode ser concorrente")
        if not ig.get("sinais_cidade") and (ig.get("followers_count") or 0) > 50000:
            alertas.append("perfil grande sem a cidade da loja: pode ser o perfil nacional da rede, nao a unidade local")
        prova_pijama = ([{"onde": "bio", "trecho": PIJAMA.search(ig.get("biography") or "").group(0)}] if PIJAMA.search(ig.get("biography") or "") else []) + \
            [{"onde": p.get("permalink"), "data": p["timestamp"][:10], "trecho": (p.get("caption") or "")[max(0, PIJAMA.search(p.get("caption") or "").start() - 60):][:160]}
             for p in posts if PIJAMA.search(p.get("caption") or "")]
        f.update({"instagram": "@" + ig["username"], "nome_perfil": ig.get("name"), "seguidores": ig.get("followers_count"),
                  "bio": ig.get("biography"), "site": ig.get("website"), "cidade_confirmada": ig.get("sinais_cidade") or [],
                  "dias_desde_ultimo_post": ult, "alertas": alertas, "pijama_automatico": prova_pijama, "marcas_citadas": loja.get("marcas_citadas", []),
                  "posts": [{"data": p["timestamp"][:10], "link": p.get("permalink"), "legenda": (p.get("caption") or "")[:400]} for p in posts]})
        out.append(f)
    json.dump(out, open(saida, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(out)} fichas -> {saida} ({sum(1 for f in out if f.get('instagram'))} com Instagram)")


def calcular(r, ficha):
    """Retorna (nota, status, motivo)."""
    if r.get("vende_atacado") or r.get("marca_propria") == "sim":
        return 0, "descartado", "vende no atacado" if r.get("vende_atacado") else "marca propria"
    n = RUB["vende_pijama"].get(r.get("vende_pijama"), 0) + RUB["multimarca"].get(r.get("multimarca"), 0)
    if r.get("segmento_lingerie_ou_praia"): n += RUB["segmento_lingerie_ou_praia_com_pijama"]
    ult = ficha.get("dias_desde_ultimo_post")
    if ult is not None and ult <= 60: n += RUB["ativa_recente_60d_ou_site_no_ar"]
    n += RUB["cnpj_ativo_cnae_compativel"]           # so chega aqui lead validado
    if ficha.get("marcas_citadas"): n += RUB["divulga_marca_de_pijama_de_terceiros"]
    n = min(n, 10)
    if r.get("vende_pijama") == "nao":
        return n, "descartado", "nao vende pijama (bio e posts)"
    if n >= CORTE["qualificado_min"]:
        return n, "qualificado", None
    if n >= CORTE["a_verificar_min"]:
        return n, "validado", "a verificar"
    return n, "descartado", f"nota {n} abaixo do corte"


def nota(respostas, coleta, saida, lote_id=None):
    fich = {(f.get("cnpj") or str(f.get("lead_id"))): f for f in json.load(open(coleta, encoding="utf-8"))}
    hoje = datetime.now().strftime("%Y-%m-%d")
    sql, resumo = Lote("analista_redes"), {"qualificado": 0, "a_verificar": 0, "descartado": 0, "sem_instagram": 0}
    for r in json.load(open(respostas, encoding="utf-8")):
        chave = r.get("cnpj") or str(r.get("lead_id"))
        f = fich.get(chave, {})
        ref = {"lead_id": r["lead_id"]} if r.get("lead_id") else {"cnpj": r["cnpj"]}
        if not f.get("instagram"):
            sql.evidencia("instagram", "Instagram nao encontrado: " + "; ".join(f.get("tentativas", []))[:500],
                          "Instagram Graph API (Business Discovery), " + hoje, **ref)
            sql.atualizar({"proxima_acao": "Instagram nao encontrado: Google Maps ou busca manual"}, **ref)
            resumo["sem_instagram"] += 1; continue
        fonte = FONTE_IG.format(h=f["instagram"], d=hoje)
        auto = f.get("pijama_automatico") or []
        # Conferencia automatica: a leitura do agente nao pode contrariar o que esta escrito nos posts.
        if auto and r.get("vende_pijama") in (None, "", "a verificar", "nao", "provavel"):
            novo = "sim" if len(auto) >= 2 or any(a["onde"] == "bio" for a in auto) else "provavel"
            if novo != r.get("vende_pijama") and not (novo == "provavel" and r.get("vende_pijama") == "provavel"):
                sql.evidencia("vende_pijama", f"ajuste automatico: {r.get('vende_pijama') or 'vazio'} -> {novo}; "
                              + "; ".join(f"{a.get('data', 'bio')} {a['trecho'][:90]} {a['onde'] if a['onde'] != 'bio' else ''}" for a in auto[:4]), fonte, **ref)
                r["vende_pijama"] = novo
        # Revende marca de pijama de terceiros (config/marcas_pijama.json) = vende pijama e e multimarca (decisao do humano, 18/12/2026).
        if f.get("marcas_citadas"):
            marcas = ", ".join(sorted({m["marca"] for m in f["marcas_citadas"]}))[:120]
            ajuste = {}
            if not str(r.get("vende_pijama") or "").startswith("sim"): ajuste["vende_pijama"] = "sim"
            if r.get("multimarca") != "sim": ajuste["multimarca"] = "sim"
            if r.get("marca_propria") in (None, "", "a verificar", "nao identificado"): ajuste["marca_propria"] = f"nao (revende {marcas})"
            if ajuste:
                sql.evidencia("revende_marca", f"ajuste automatico por revender {marcas}: "
                              + "; ".join(f"{k} {r.get(k) or 'vazio'} -> {v}" for k, v in ajuste.items()), fonte, **ref)
                r.update(ajuste)
        n, status, motivo = calcular(r, f)
        verif = "confirmado" if f.get("cidade_confirmada") else "a verificar"
        sql.canal("instagram", f["instagram"], fonte, verif, **ref)
        # bio e site guardados: o Cacador de WhatsApp le daqui em vez de consultar a Meta de novo
        sql.evidencia("instagram_bio", json.dumps({"instagram": f["instagram"], "bio": f.get("bio") or "", "site": f.get("site") or "",
                                                   "seguidores": f.get("seguidores"), "dias_desde_ultimo_post": f.get("dias_desde_ultimo_post"),
                                                   "posts_com_pijama": len([a for a in f.get("pijama_automatico") or [] if a.get("onde") != "bio"]),
                                                   "posts_lidos": len(f.get("posts") or [])},
                                                  ensure_ascii=False)[:1500], fonte, **ref)
        for e in r.get("evidencias", []):
            sql.evidencia("analise", e, fonte, **ref)
        for m in f.get("marcas_citadas", []):
            sql.evidencia("marca_terceiros", f"{m['marca']}: {m['trecho']} {m.get('link') or ''}", fonte, **ref)
        sql.evidencia("nota_fit", f"{n} ({status}{' - ' + motivo if motivo else ''}); respostas: "
                      + json.dumps({k: r.get(k) for k in ('vende_pijama', 'multimarca', 'marca_propria', 'segmento_lingerie_ou_praia', 'vende_atacado')}, ensure_ascii=False),
                      "rubrica config/icp.json", **ref)
        campos = {"nota_fit": n, "vende_pijama": r.get("vende_pijama"), "multimarca": r.get("multimarca"),
                  "marca_propria": r.get("marca_propria")}
        if f.get("marcas_citadas"):   # divulga marca de pijama de terceiros = cliente de concorrente (prioridade no funil)
            campos["cliente_concorrente"] = ", ".join(sorted({m["marca"] for m in f["marcas_citadas"]}))[:200]
        if status == "descartado":
            campos.update(status="descartado", motivo_descarte=f"{motivo} (Instagram {f['instagram']})"); resumo["descartado"] += 1
        elif status == "qualificado":
            campos.update(status="qualificado", proxima_acao="Etapa 4: WhatsApp"); resumo["qualificado"] += 1
        else:
            campos["proxima_acao"] = f"A verificar (nota {n}): revisao humana"; resumo["a_verificar"] += 1
        sql.atualizar(campos, so_se_status=["validado"], **ref)
        # lead sem CNPJ ainda (achado no Maps ou citado por concorrente): guarda a nota e o motivo, sem pular etapa
        if status == "descartado":
            sql.atualizar(campos, so_se_status=["bruto"], **ref)
        else:
            sql.atualizar({k: v for k, v in campos.items() if k not in ("status", "proxima_acao")} |
                          {"proxima_acao": f"Achar o CNPJ (Instagram ja analisado: nota {n}, {status})"}, so_se_status=["bruto"], **ref)
        print(f"{f['nome'][:30]:30} {f['instagram']:28} nota {n:2} -> {status} {motivo or ''}")
    resumo["mensagens_enviadas"] = 0
    meta = sum(1 for f in fich.values() for t in f.get("tentativas", []) if "nao consultado" not in t)
    resumo["consultas_meta"] = meta
    sql.execucao(lote_id, resumo, consumo={"meta_graph": meta})
    sql.salvar(saida)
    print(json.dumps(resumo, ensure_ascii=False))


if __name__ == "__main__":
    a = sys.argv[1:]
    lote = a[a.index("--lote") + 1] if "--lote" in a else None
    if a[0] == "fichas":
        fichas(a[1], a[2])
    elif a[0] == "nota":
        nota(a[1], a[2], a[3], lote)
    else:
        sys.exit(__doc__)
