"""Etapa 2a - Proximidade de clientes ativos. Roda logo depois do Validador de CNPJ, antes de gastar cota
de Google e Meta com a loja.

1. Da coordenada as lojas do funil que ainda nao tem (uma vez por loja): endereco da Receita (receita_estab)
   ou, se nao houver, o endereco da ficha do Google Maps. Google Places so com location (cota de
   geocodificacao, separada da do Localizador). So na rodada completa (--sem-google nas rodadas extras).
2. Chama checar_proximidade(empresa, raio, meses) no banco: loja a ate raio_km (linha reta) de um cliente
   ativo (comprou nos ultimos N meses) vira status 'perto_de_cliente' e vai para a revisao humana.
   O agente NUNCA libera nem descarta essas lojas: so o humano, no escritorio (decidir_proximidade).

Nao envia nada a ninguem. Gera SQL para o agente aplicar no Supabase.

Uso:
  python3 pipeline/proximidade.py --consulta        -> imprime a consulta das lojas sem coordenada
  python3 pipeline/proximidade.py <lojas.json> <saida.sql> [--lote LOTE] [--sem-google]
    lojas.json: resultado da consulta LOJAS_SEM_COORDENADA (abaixo), salvo em arquivo.
"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sql import Lote, q
import places_api

RAIZ = Path(__file__).resolve().parent.parent
CFG = json.loads((RAIZ / "config/maestro.json").read_text(encoding="utf-8"))
PROX = CFG["proximidade"]
MAX_LOJAS = CFG["limites_por_etapa"]["geocodificacao"].get("max_lojas_por_rodada", 40)

# Consulta que o agente roda (execute_sql) para montar lojas.json
LOJAS_SEM_COORDENADA = f"""select coalesce(json_agg(x), '[]') from (
  select l.id, l.nome, l.cidade, l.uf, r.endereco, r.bairro, r.cep,
         (select e.valor from evidencias e where e.lead_id = l.id and e.campo = 'google_maps'
            and e.valor not ilike 'nao encontrada%' order by e.id desc limit 1) maps
  from leads l left join receita_estab r on r.cnpj = l.cnpj
  where l.empresa_id = 1 and l.lat is null and l.cnpj is not null
    and l.status in ('validado','qualificado','com_whatsapp','pronto_para_envio')
  order by l.prioridade_pontos desc nulls last, l.id limit {MAX_LOJAS}) x"""


def endereco_da_loja(l):
    """Texto para geocodificar e a origem dele. Receita primeiro (endereco do CNPJ); senao, o do Maps."""
    if l.get("endereco"):
        cid = f"{l.get('cidade') or ''} - {l.get('uf') or 'SC'}".strip(" -")
        return ", ".join(x for x in (l["endereco"], l.get("bairro"), cid, l.get("cep")) if x), "receita"
    if l.get("maps") and "|" in l["maps"]:
        return l["maps"].split("|")[1].strip(), "google_maps"
    return None, None


def main(entrada, saida, lote_id=None, sem_google=False):
    lojas = json.load(open(entrada, encoding="utf-8"))
    sql = Lote("proximidade")
    resumo = {"lojas_sem_coordenada": len(lojas), "geocodificadas": 0, "nao_achou": 0, "sem_endereco": 0,
              "parou_no_limite": None, "mensagens_enviadas": 0}
    for l in ([] if sem_google else lojas):
        texto, origem = endereco_da_loja(l)
        if not texto:
            resumo["sem_endereco"] += 1
            continue
        try:
            g = places_api.geocodificar(texto)
        except places_api.LimitePlaces as err:
            resumo["parou_no_limite"] = str(err)
            break
        if not g:
            resumo["nao_achou"] += 1
            sql.evidencia("geolocalizacao", f"Endereco nao achado no Google ({texto})", "google places (geocodificacao)", lead_id=l["id"])
            continue
        resumo["geocodificadas"] += 1
        sql.atualizar({"lat": g["lat"], "lng": g["lng"], "geo_precisao": g["precisao"],
                       "geo_fonte": f"google places (geocodificacao) do endereco da {origem}"}, lead_id=l["id"])
        sql.evidencia("geolocalizacao", f"{g['lat']:.5f}, {g['lng']:.5f} | precisao {g['precisao']} | {g['endereco_google']} "
                      f"| endereco usado ({origem}): {texto}"[:900], "google places (geocodificacao)", lead_id=l["id"])
        time.sleep(0.2)
    # a conferencia em si e no banco (todas as lojas com coordenada e sem decisao, nao so as de hoje)
    sql.add(f"create temp table _prox on commit drop as select checar_proximidade(1, {q(PROX['raio_km'])}, "
            f"{q(PROX['cliente_ativo_meses'])}) r")
    resumo["geocodificacoes"] = places_api.geocodificacoes_nesta_execucao()
    resumo["raio_km"], resumo["cliente_ativo_meses"] = PROX["raio_km"], PROX["cliente_ativo_meses"]
    ins = (f"insert into execucoes (etapa, lote_id, resumo) select 'proximidade', {q(lote_id)}, "
           f"{q(json.dumps(resumo, ensure_ascii=False))}::jsonb || jsonb_build_object('perto_de_cliente', "
           f"jsonb_array_length(r->'perto'), 'verificadas', r->'verificadas') from _prox")
    if resumo["geocodificacoes"]:
        sql.add(f"with e as ({ins} returning id) insert into consumo (execucao_id, etapa, lote_id, recurso, unidades) "
                f"select e.id, 'proximidade', {q(lote_id)}, 'google_geocodificacao', {resumo['geocodificacoes']} from e")
    else:
        sql.add(ins)
    sql.salvar(saida)
    print(json.dumps(resumo, ensure_ascii=False))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--consulta"]:
        print(LOJAS_SEM_COORDENADA); sys.exit()
    if len(a) < 2:
        sys.exit(__doc__)
    opc = {a[i]: a[i + 1] for i in range(2, len(a) - 1, 2) if a[i] == "--lote"}
    main(a[0], a[1], opc.get("--lote"), "--sem-google" in a)
