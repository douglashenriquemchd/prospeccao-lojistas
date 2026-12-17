"""Etapa 7 - Maestro: le o estado do banco (Supabase) e decide o proximo passo pelas regras de
config/maestro.json. Nao envia mensagens e nao muda criterios: so decide a fila e PROPOE o resto.

Uso:
  python3 pipeline/maestro.py sql                    -> imprime a consulta (o agente roda no Supabase)
  python3 pipeline/maestro.py decidir <estado.json> [--saida relatorio.md]
Saida: relatorio em Markdown + JSON {"acoes": [...], "freios": [...], "propostas": [...]}.
"""
import argparse, json, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import RAIZ
import meta_api
import places_api

SQL = """select json_build_object(
 'agora', now(),
 'lotes', (select coalesce(json_agg(json_build_object('id',l.id,'onda',l.onda,'regiao',l.regiao,
     'aprovado_envio_em',l.aprovado_envio_em,'criado_em',l.criado_em,
     'status',(select coalesce(json_object_agg(status,n),'{}') from (select status,count(*) n from leads where lote_id=l.id group by status) s),
     'aguardando_humano',(select count(*) from leads where lote_id=l.id and status in ('bruto','validado')
        and (proxima_acao ilike 'a verificar%' or proxima_acao ilike 'confirmar%'
             or (proxima_acao ilike 'instagram%nao encontrado%'
                 and exists(select 1 from evidencias ev where ev.lead_id=leads.id and ev.campo='google_maps')))),
   'fila_localizador',(select count(*) from leads where lote_id=l.id and status='validado'
        and not exists(select 1 from evidencias ev where ev.lead_id=leads.id and ev.campo='google_maps')))
   order by l.criado_em),'[]') from lotes l),
 'mensagens', (select coalesce(json_object_agg(status,n),'{}') from (select status,count(*) n from mensagens group by status) s),
 'respostas_sem_atendimento', (select coalesce(json_agg(json_build_object('lead_id',lead_id,'respondida_em',respondida_em)),'[]')
     from mensagens m where respondida_em is not null and exists (select 1 from leads where id=m.lead_id and status='respondeu')),
 'opt_out_por_lote', (select coalesce(json_object_agg(lote_id,n),'{}') from (select l.lote_id,count(*) n from opt_out o join leads l on l.cnpj=o.valor and o.tipo='cnpj' group by 1) s),
 'execucoes_recentes', (select coalesce(json_agg(e order by e.id desc),'[]') from (select id,etapa,lote_id,executado_em,resumo->>'erro' erro from execucoes order by id desc limit 30) e))"""

ETAPAS = [("bruto", "2_cnpj (validar CNPJ)"),
          ("validado", "localizador (Google Maps) e depois 3_redes (Instagram/site e nota)"),
          ("qualificado", "4_whatsapp"), ("com_whatsapp", "5_redator (rascunhos)"),
          ("pronto_para_envio", "AGUARDA APROVACAO HUMANA do lote")]


def horas(desde, agora):
    a = datetime.fromisoformat(str(agora).replace("Z", "+00:00"))
    d = datetime.fromisoformat(str(desde).replace("Z", "+00:00"))
    return (a - d).total_seconds() / 3600


def decidir(e, cfg):
    acoes, freios, propostas = [], [], []
    fr = cfg["freios_automaticos"]
    # freios
    erros = [x for x in e["execucoes_recentes"] if x.get("erro")]
    por_etapa = {}
    for x in e["execucoes_recentes"]:
        por_etapa.setdefault(x["etapa"], []).append(bool(x.get("erro")))
    for etapa, seq in por_etapa.items():
        if len(seq) >= fr["falhas_seguidas_mesma_etapa"] and all(seq[:fr["falhas_seguidas_mesma_etapa"]]):
            freios.append(f"etapa {etapa}: {fr['falhas_seguidas_mesma_etapa']} falhas seguidas -> pausada")
    for lote, n in e["opt_out_por_lote"].items():
        env = next((sum(v for k, v in l["status"].items() if k in ("enviado", "respondeu", "pedido"))
                    for l in e["lotes"] if l["id"] == lote), 0)
        if env and n / env > fr["opt_out_no_lote_acima_de"]:
            freios.append(f"lote {lote}: opt-out {n}/{env} acima do limite -> envios pausados")
    mcfg = cfg["limites_por_etapa"]["meta_api"]
    expira = mcfg.get("token_expira_em")
    if expira:
        dias = (datetime.fromisoformat(expira).date() - datetime.now(timezone.utc).date()).days
        if dias <= mcfg.get("token_freio_dias_antes", 7):
            freios.append(f"token da Meta expira em {dias} dias ({expira}): Instagram vai parar. Gerar token novo/permanente JA (decisao humana)")
        elif dias <= mcfg.get("token_aviso_dias_antes", 30):
            propostas.append(f"token da Meta expira em {dias} dias ({expira}): gerar token permanente de usuario do sistema (decisao humana)")
    pl = places_api.situacao()
    if not pl["habilitado"]:
        propostas.append("Localizador (Google Maps) desligado: falta a chave do Google Places ou aprovacao (decisao humana)")
    elif pl["buscas_mes"] >= cfg["freios_automaticos"]["gasto_mensal_acima_de_fracao_do_orcamento"] * pl["max_mes"]:
        freios.append(f"Google Places: {pl['buscas_mes']}/{pl['max_mes']} buscas no mes (perto do teto da cota gratuita) -> Localizador pausado")
    meta = meta_api.situacao()
    if meta.get("bloqueado_ate") and meta["bloqueado_ate"] > datetime.now(timezone.utc).isoformat():
        freios.append(f"Instagram (Meta API) em espera ate {meta['bloqueado_ate']} ({meta.get('motivo_bloqueio')})")

    # fila por lote
    aguardando = []
    for l in e["lotes"]:
        st = dict(l["status"])
        humano = l.get("aguardando_humano", 0)
        if humano:
            st["validado"] = max(0, st.get("validado", 0) - humano)
            propostas.append(f"lote {l['id']}: {humano} lojas esperam revisao humana (a verificar / sem Instagram)")
        for status, etapa in ETAPAS:
            if st.get(status):
                if status == "pronto_para_envio":
                    if not l["aprovado_envio_em"]:
                        aguardando.append(l["id"])
                        propostas.append(f"lote {l['id']}: {st[status]} mensagens prontas. Aprovar envio? (decisao humana)")
                    continue
                if status == "validado" and any("Instagram" in f for f in freios):
                    continue
                acoes.append({"lote": l["id"], "etapa": etapa, "leads": st[status]})

    # abrir lote novo?
    ab = cfg["abrir_proximo_lote"]
    fila_qualif = sum(l["status"].get("bruto", 0) + l["status"].get("validado", 0) - l.get("aguardando_humano", 0)
                      for l in e["lotes"])
    atrasadas = [r for r in e["respostas_sem_atendimento"]
                 if horas(r["respondida_em"], e["agora"]) > 24 * ab["respostas_sem_atendimento_max_dias"]]
    motivos = []
    fila_loc = sum(l.get("fila_localizador", 0) for l in e["lotes"])
    if fila_loc:
        motivos.append(f"{fila_loc} lojas validadas ainda sem passar pelo Google Maps")
    if fila_qualif > ab["fila_qualificacao_restante_max"]:
        motivos.append(f"fila de qualificacao com {fila_qualif} leads (max {ab['fila_qualificacao_restante_max']})")
    if len(aguardando) > ab["lotes_aguardando_aprovacao_max"]:
        motivos.append(f"{len(aguardando)} lotes aguardando aprovacao")
    if atrasadas:
        motivos.append(f"{len(atrasadas)} respostas sem atendimento ha mais de {ab['respostas_sem_atendimento_max_dias']} dias")
    if motivos:
        decisao_lote = "nao abrir lote novo: " + "; ".join(motivos)
    else:
        decisao_lote = "abrir lote novo: rodar 1_cacador com a proxima faixa do pre-filtro"
        acoes.append({"lote": "novo", "etapa": "1_cacador", "leads": cfg["lote"]["tamanho_max"]})

    # proposta de nova onda (so propoe)
    meta_onda = cfg["ondas"]["metas_para_propor_avanco"]
    env = sum(sum(v for k, v in l["status"].items() if k in ("enviado", "respondeu", "pedido")) for l in e["lotes"])
    resp = sum(l["status"].get("respondeu", 0) + l["status"].get("pedido", 0) for l in e["lotes"])
    ped = sum(l["status"].get("pedido", 0) for l in e["lotes"])
    if env >= meta_onda["lojas_contatadas_min"]:
        if resp / env >= meta_onda["taxa_resposta_min"] and ped >= meta_onda["pedidos_min"]:
            propostas.append("metas da onda atingidas: propor avancar para a proxima regiao (decisao humana)")
        else:
            propostas.append("volume atingido sem resultado: propor ajuste de mensagem/criterios antes de avancar")
    if freios:
        acoes = [a for a in acoes if not a["etapa"].startswith(("5_", "6_"))]
    return {"acoes": acoes, "freios": freios, "propostas": propostas, "decisao_lote": decisao_lote,
            "funil": {"contatadas": env, "respostas": resp, "pedidos": ped}, "mensagens_enviadas_por_esta_execucao": 0}


def relatorio(e, d):
    L = [f"# Maestro - {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC", "", "## Freios", ""]
    L += [f"- {f}" for f in d["freios"]] or ["- nenhum"]
    L += ["", "## Funil por lote", "", "| lote | " + " | ".join(s for s, _ in ETAPAS) + " | descartado |", "|---" * 7 + "|"]
    for l in e["lotes"]:
        L.append(f"| {l['id']} | " + " | ".join(str(l["status"].get(s, 0)) for s, _ in ETAPAS)
                 + f" | {l['status'].get('descartado', 0)} |")
    L += ["", "## Proximas acoes (automaticas, dentro dos limites)", ""]
    L += [f"- {a['lote']}: {a['etapa']} ({a['leads']} leads)" for a in d["acoes"]] or ["- nada a fazer"]
    L += ["", f"**Lote novo:** {d['decisao_lote']}", "", "## Propostas (precisam de aprovacao humana)", ""]
    L += [f"- {p}" for p in d["propostas"]] or ["- nenhuma"]
    L += ["", "Nenhuma mensagem foi enviada pelo Maestro."]
    return "\n".join(L) + "\n"


def main():
    a = argparse.ArgumentParser(); a.add_argument("cmd"); a.add_argument("estado", nargs="?"); a.add_argument("--saida")
    o = a.parse_args()
    if o.cmd == "sql":
        print(SQL); return
    cfg = json.load(open(RAIZ / "config/maestro.json", encoding="utf-8"))
    e = json.load(open(o.estado, encoding="utf-8"))
    d = decidir(e, cfg); txt = relatorio(e, d)
    if o.saida: open(o.saida, "w", encoding="utf-8").write(txt)
    print(txt); print(json.dumps(d, ensure_ascii=False))


if __name__ == "__main__":
    main()
