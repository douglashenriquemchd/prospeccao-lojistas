"""Etapa 6 - Disparador/SDR. HOJE SO SIMULA: nao existe codigo de envio neste arquivo.

Uso: python3 pipeline/6_disparador.py <estado.json> [--saida plano.md]
<estado.json>: exportado do Supabase com SQL_ESTADO (lote, mensagens, opt-out, envios de hoje).

Antes de qualquer envio, TODAS as travas abaixo precisam passar. Enquanto config/maestro.json
"whatsapp.habilitado" for false, o resultado e so um plano (o que seria enviado e o que esta bloqueado).
  1. lote com aprovacao humana registrada (lotes.aprovado_envio_em e aprovado_por)
  2. mensagem com status 'aprovada' e para numero 'confirmado'
  3. numero/CNPJ sem opt-out; loja nao esta 'perto_de_cliente' nem a ate raio_km de um cliente ativo
     sem liberacao humana (regra de proximidade, conferida de novo aqui: o cliente pode ter sido importado depois)
  4. limite diario (envios_por_dia_inicial ... teto) e freios do Maestro
  5. numero exclusivo de prospeccao + modelo aprovado pela Meta + orcamento > 0
Respostas: SAIR/PARAR/... -> opt-out imediato. Positiva -> encaminhar ao vendedor; negativa -> sem interesse; ambigua -> revisao humana. Sem follow-up (modelo unico).
"""
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import RAIZ

SQL_ESTADO = """select json_build_object(
 'lote', (select row_to_json(x) from lotes x where id = '{lote}'),
 'mensagens', (select coalesce(json_agg(m),'[]') from (select m.*, l.status as lead_status, l.proximidade_decisao,
     case when l.lat is not null then cliente_mais_proximo(l.lat, l.lng, l.empresa_id, {meses}) end as cliente_proximo
     from mensagens m join leads l on l.id = m.lead_id where m.lote_id = '{lote}' and m.status in ('rascunho','aprovada')) m),
 'opt_out', (select coalesce(json_agg(o),'[]') from opt_out o),
 'enviadas_hoje', (select count(*) from mensagens where enviada_em::date = current_date),
 'enviadas_lote', (select count(*) from mensagens where lote_id = '{lote}' and status = 'enviada'))"""


def travas_gerais(cfg, estado):
    w, orc = cfg["whatsapp"], cfg["orcamento_mensal_brl"]
    lote = estado.get("lote") or {}
    t = []
    if not lote.get("aprovado_envio_em") or not lote.get("aprovado_por"):
        t.append("lote sem aprovacao humana de envio")
    if not w["habilitado"]:
        t.append("envio desligado em config/maestro.json (whatsapp.habilitado=false)")
    if not w["numero_exclusivo_prospeccao"]:
        t.append("sem numero exclusivo de prospeccao configurado")
    if not w["modelo_aprovado_meta"]:
        t.append("sem modelo de mensagem aprovado pela Meta")
    if not orc.get("whatsapp_cloud_api"):
        t.append("orcamento do WhatsApp = 0")
    return t


def main():
    a = argparse.ArgumentParser(); a.add_argument("estado"); a.add_argument("--saida")
    o = a.parse_args()
    cfg = json.load(open(RAIZ / "config/maestro.json", encoding="utf-8"))
    estado = json.load(open(o.estado, encoding="utf-8"))
    lim = cfg["limites_por_etapa"]["disparador"]
    vagas = max(0, lim["envios_por_dia_inicial"] - int(estado.get("enviadas_hoje") or 0))
    opt = {(x["tipo"], x["valor"]) for x in estado.get("opt_out", [])}
    gerais = travas_gerais(cfg, estado)
    linhas = [f"# Plano do Disparador - lote {(estado.get('lote') or {}).get('id')}", "",
              "**Nenhuma mensagem foi enviada.** Este arquivo nao tem codigo de envio.", "",
              "## Travas gerais", ""] + ([f"- BLOQUEADO: {t}" for t in gerais] or ["- todas ok"])
    linhas += ["", f"Vagas hoje pelo limite diario: {vagas}", "", "## Mensagens", "",
               "| lead | para | status | situacao |", "|---|---|---|---|"]
    prontas = 0
    for m in estado.get("mensagens", []):
        motivo = []
        if m["status"] != "aprovada": motivo.append("mensagem nao aprovada")
        if m.get("lead_status") == "perto_de_cliente":
            motivo.append("loja perto de cliente ativo: esperando decisao humana")
        cp = m.get("cliente_proximo") or {}
        if (cp.get("distancia_km") is not None and float(cp["distancia_km"]) <= cfg["proximidade"]["raio_km"]
                and m.get("proximidade_decisao") != "liberado"):
            motivo.append(f"a {cp['distancia_km']} km do cliente ativo {cp.get('nome')}: rodar a etapa de proximidade")
        if ("telefone", m["para"]) in opt or ("whatsapp", m["para"]) in opt: motivo.append("opt-out")
        if not motivo and not gerais and prontas >= vagas: motivo.append("limite diario")
        if not motivo and not gerais: prontas += 1
        linhas.append(f"| {m['lead_id']} | {m['para'][:-4]}**** | {m['status']} | {', '.join(motivo + gerais[:1]) or 'enviaria'} |")
    txt = "\n".join(linhas) + "\n"
    if o.saida: open(o.saida, "w", encoding="utf-8").write(txt)
    print(txt)
    print(json.dumps({"enviaria": prontas if not gerais else 0, "travas": gerais, "mensagens_enviadas": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
