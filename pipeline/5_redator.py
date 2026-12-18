"""Etapa 5 - Redator: monta o lote com o modelo UNICO de primeiro contato (texto fixo, sem variaveis).

Uso: python3 pipeline/5_redator.py <leads.json> <saida.sql> --lote LOTE [--modelo primeiro-contato-v1]
<leads.json>: exportado do Supabase com SQL_LEADS (leads 'com_whatsapp' do lote + WhatsApp confirmado).
O texto vem de config/mensagens/padrao.json, aprovado pelo humano em 15/12/2026; o Redator nao escreve nem altera nada.
Sem follow-up. Gera rascunhos (mensagens.status='rascunho') e muda o lead para 'pronto_para_envio'.
NAO envia nada. O envio depende da aprovacao humana do lote (lotes.aprovado_envio_em) - etapa 6.
Travas: so WhatsApp 'confirmado'; nenhum nome de marca concorrente no texto; frase de saida obrigatoria;
lead com opt-out e pulado; loja sem CNPJ ativo e pulada; cliente atual da Anna Kock (tabela clientes_anna_kock) e pulado.
"""
import argparse, json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import RAIZ
from sql import Lote, q

SQL_LEADS = """select coalesce(json_agg(json_build_object('id',l.id,'nome',l.nome,'cidade',l.cidade,'cnpj',l.cnpj,
 'whatsapp',(select c.valor from canais c where c.lead_id=l.id and c.tipo='whatsapp' and c.verificado = 'confirmado' limit 1))
 order by l.prioridade_pontos desc nulls last, l.id),'[]')
 from leads l where l.lote_id = '{lote}' and l.status = 'com_whatsapp'
 and l.cnpj is not null and l.cnpj_situacao = 'ATIVA'
 and not exists (select 1 from mensagens m where m.lead_id = l.id and m.sequencia = 0)
 and coalesce(l.proxima_acao,'') not ilike 'conta-chave%'
 and eh_cliente_anna_kock(l.id) is null
 and not exists (select 1 from opt_out o where (o.tipo='cnpj' and o.valor=l.cnpj)
   or (o.tipo='telefone' and o.valor in (select valor from canais where lead_id=l.id)))"""


def termos_concorrentes():
    c = json.load(open(RAIZ / "config/concorrentes.json", encoding="utf-8"))
    termos = []
    for m in c["marcas"]:
        termos += [m["nome"]] + m.get("termos_post", []) + m.get("termos_nome", [])
    p = json.load(open(RAIZ / "config/marcas_pijama.json", encoding="utf-8"))
    for m in p["marcas"]:
        termos += [m["nome"]] + m.get("termos", [])
    return {t.lower() for t in termos if len(t) >= 4}


def main():
    a = argparse.ArgumentParser()
    a.add_argument("leads"); a.add_argument("saida")
    a.add_argument("--lote", required=True); a.add_argument("--modelo", default=None)
    o = a.parse_args()
    cfg = json.load(open(RAIZ / "config/mensagens/padrao.json", encoding="utf-8"))
    o.modelo = o.modelo or cfg["modelo_padrao"]
    modelo = cfg["modelos"][o.modelo]
    proibidas = termos_concorrentes() | {p.lower() for p in cfg["palavras_proibidas"]}

    s = Lote("5_redator"); feitos, pulados = 0, []
    for l in json.load(open(o.leads, encoding="utf-8")):
        if not l.get("whatsapp"):
            pulados.append((l["nome"], "sem whatsapp confirmado")); continue
        texto = modelo["texto"]  # modelo unico, igual para todas as lojas
        achou = [p for p in proibidas if re.search(r"\b" + re.escape(p) + r"\b", texto.lower())]
        if achou:
            pulados.append((l["nome"], f"texto cita termo proibido: {achou}")); continue
        if "SAIR" not in texto:
            pulados.append((l["nome"], "sem opcao de sair")); continue
        s.add("insert into mensagens (lead_id, lote_id, modelo, sequencia, texto, para) values "
              f"({int(l['id'])}, {q(o.lote)}, {q(o.modelo)}, {modelo['sequencia']}, {q(texto)}, {q(l['whatsapp'])}) "
              "on conflict (lead_id, sequencia) do nothing")
        s.atualizar({"status": "pronto_para_envio", "proxima_acao": "aguardando aprovacao do lote"},
                    lead_id=l["id"], so_se_status=["com_whatsapp"])
        feitos += 1
    resumo = {"rascunhos": feitos, "pulados": pulados, "mensagens_enviadas": 0}
    s.execucao(o.lote, resumo); s.salvar(o.saida)
    print(json.dumps(resumo, ensure_ascii=False))


if __name__ == "__main__":
    main()
