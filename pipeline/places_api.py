"""Porta unica para o Google Places (Text Search, API nova). Usado pelo Localizador.

- So este modulo chama o Google. Orcamento em config/maestro.json -> limites_por_etapa.google_places:
  max_buscas_por_dia, max_buscas_por_mes (abaixo da cota gratuita) e max_buscas_por_execucao.
- Desligado enquanto google_places.habilitado = false (sem chave ou sem aprovacao).
- A chave nao fica no codigo: o proxy do ambiente injeta o cabecalho X-Goog-Api-Key nas
  chamadas a places.googleapis.com. Fora desse ambiente, use a variavel GOOGLE_PLACES_KEY.
- Pede site e telefone: isso cobra no nivel Enterprise do Text Search (cota gratuita 1.000/mes).
- Estado em .estado/places_api.json (fora do git).

Uso: python3 pipeline/places_api.py            -> mostra o consumo do dia e do mes
"""
import json, os, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent.parent
CFG = json.loads((RAIZ / "config/maestro.json").read_text(encoding="utf-8"))["limites_por_etapa"]["google_places"]
ESTADO = RAIZ / ".estado" / "places_api.json"
URL = "https://places.googleapis.com/v1/places:searchText"
CAMPOS = ",".join("places." + c for c in (
    "id", "displayName", "formattedAddress", "businessStatus", "primaryType", "types",
    "websiteUri", "nationalPhoneNumber", "internationalPhoneNumber", "googleMapsUri",
    "rating", "userRatingCount", "location"))   # nota e avaliacoes: mesmo nivel Enterprise, sem custo a mais
BR = ZoneInfo("America/Sao_Paulo")
_nesta_execucao = 0


class LimitePlaces(Exception):
    """Nao chamar o Google agora (desligado, teto do dia/mes/execucao ou erro de cota)."""


def _ler():
    try:
        return json.loads(ESTADO.read_text())
    except (FileNotFoundError, ValueError):
        return {"buscas": []}


def _contagem(e):
    agora = datetime.now(BR)
    datas = [datetime.fromisoformat(t).astimezone(BR) for t in e["buscas"]]
    hoje = sum(1 for d in datas if d.date() == agora.date())
    mes = sum(1 for d in datas if (d.year, d.month) == (agora.year, agora.month))
    # o contador local se perde quando a maquina e trocada: o agente le o consumo do banco antes de rodar
    # (tabela consumo, recurso google_places) e passa o maior valor por estas variaveis
    hoje = max(hoje, int(os.environ.get("PLACES_USADAS_HOJE", 0) or 0))
    mes = max(mes, int(os.environ.get("PLACES_USADAS_MES", 0) or 0))
    return hoje, mes


def situacao():
    e = _ler()
    hoje, mes = _contagem(e)
    return {"habilitado": CFG.get("habilitado", False), "buscas_hoje": hoje, "max_dia": CFG["max_buscas_por_dia"],
            "buscas_mes": mes, "max_mes": CFG["max_buscas_por_mes"], "cota_gratuita_mes": CFG["cota_gratuita_mes"],
            "ultimo_erro": e.get("ultimo_erro")}


def buscar(texto, page_size=5):
    """Uma busca de texto ("nome, endereco, cidade - SC"). Retorna a lista de lugares (ate page_size, max 20).
    Cada chamada conta 1 busca na cota, com 5 ou 20 resultados."""
    global _nesta_execucao
    if not CFG.get("habilitado"):
        raise LimitePlaces("Google Places desligado (config/maestro.json -> google_places.habilitado)")
    e = _ler()
    hoje, mes = _contagem(e)
    if hoje >= CFG["max_buscas_por_dia"]:
        raise LimitePlaces(f"teto do dia ({CFG['max_buscas_por_dia']} buscas) atingido")
    if mes >= CFG["max_buscas_por_mes"]:
        raise LimitePlaces(f"teto do mes ({CFG['max_buscas_por_mes']} buscas) atingido")
    if _nesta_execucao >= CFG["max_buscas_por_execucao"]:
        raise LimitePlaces(f"teto por execucao ({CFG['max_buscas_por_execucao']}) atingido")
    corpo = json.dumps({"textQuery": texto, "languageCode": "pt-BR", "regionCode": "BR", "pageSize": max(1, min(int(page_size), 20))}).encode()
    req = urllib.request.Request(URL, data=corpo, method="POST", headers={
        "Content-Type": "application/json", "X-Goog-FieldMask": CAMPOS,
        "X-Goog-Api-Key": os.environ.get("GOOGLE_PLACES_KEY", "injetada-pelo-proxy")})
    # Conta antes da resposta: uma busca enviada conta na cota mesmo se der erro.
    limite = datetime.now(timezone.utc) - timedelta(days=40)
    e["buscas"] = [t for t in e["buscas"] if datetime.fromisoformat(t) > limite]
    e["buscas"].append(datetime.now(timezone.utc).isoformat())
    _nesta_execucao += 1
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            dados = json.loads(r.read())
    except urllib.error.HTTPError as err:
        msg = (err.read() or b"")[:300].decode("utf-8", "replace")
        e["ultimo_erro"] = f"HTTP {err.code}: {msg}"
        ESTADO.parent.mkdir(exist_ok=True); ESTADO.write_text(json.dumps(e, indent=1))
        if err.code in (403, 429):
            raise LimitePlaces(e["ultimo_erro"])
        raise
    e.pop("ultimo_erro", None)
    ESTADO.parent.mkdir(exist_ok=True); ESTADO.write_text(json.dumps(e, indent=1))
    return dados.get("places", [])


GEO = json.loads((RAIZ / "config/maestro.json").read_text(encoding="utf-8"))["limites_por_etapa"]["geocodificacao"]
GEO_ESTADO = RAIZ / ".estado" / "geocodificacao.json"
GEO_CAMPOS = "places.formattedAddress,places.location,places.types"   # nivel Pro: sem site/telefone
_geo_execucao = 0
PRECISAO = [("endereco", {"street_address", "premise", "subpremise", "establishment", "point_of_interest", "store",
                          "shopping_mall"}), ("rua", {"route", "intersection"}), ("cep", {"postal_code"}),
            ("bairro", {"sublocality", "sublocality_level_1", "neighborhood"})]


def precisao(tipos):
    t = set(tipos or [])
    for nome, conj in PRECISAO:
        if t & conj:
            return nome
    return "cidade"


def geocodificar(endereco):
    """Endereco em texto -> {"lat", "lng", "precisao", "endereco_google"} ou None. 1 busca na cota de geocodificacao
    (separada da cota do Localizador). Teto por dia/mes/execucao em limites_por_etapa.geocodificacao; o agente passa
    o consumo do banco em GEO_USADAS_HOJE / GEO_USADAS_MES."""
    global _geo_execucao
    if not GEO.get("habilitado"):
        raise LimitePlaces("geocodificacao desligada (config/maestro.json)")
    try:
        e = json.loads(GEO_ESTADO.read_text())
    except (FileNotFoundError, ValueError):
        e = {"buscas": []}
    agora = datetime.now(BR)
    datas = [datetime.fromisoformat(t).astimezone(BR) for t in e["buscas"]]
    hoje = max(sum(d.date() == agora.date() for d in datas), int(os.environ.get("GEO_USADAS_HOJE", 0) or 0))
    mes = max(sum((d.year, d.month) == (agora.year, agora.month) for d in datas), int(os.environ.get("GEO_USADAS_MES", 0) or 0))
    if hoje >= GEO["max_por_dia"] or mes >= GEO["max_por_mes"] or _geo_execucao >= GEO["max_por_execucao"]:
        raise LimitePlaces(f"teto da geocodificacao atingido (hoje {hoje}, mes {mes}, execucao {_geo_execucao})")
    corpo = json.dumps({"textQuery": endereco, "languageCode": "pt-BR", "regionCode": "BR", "pageSize": 1}).encode()
    req = urllib.request.Request(URL, data=corpo, method="POST", headers={
        "Content-Type": "application/json", "X-Goog-FieldMask": GEO_CAMPOS,
        "X-Goog-Api-Key": os.environ.get("GOOGLE_PLACES_KEY", "injetada-pelo-proxy")})
    limite = datetime.now(timezone.utc) - timedelta(days=40)
    e["buscas"] = [t for t in e["buscas"] if datetime.fromisoformat(t) > limite] + [datetime.now(timezone.utc).isoformat()]
    _geo_execucao += 1
    GEO_ESTADO.parent.mkdir(exist_ok=True); GEO_ESTADO.write_text(json.dumps(e))
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            lugares = json.loads(r.read()).get("places", [])
    except urllib.error.HTTPError as err:
        if err.code in (403, 429):
            raise LimitePlaces(f"HTTP {err.code}: {(err.read() or b'')[:200].decode('utf-8', 'replace')}")
        raise
    if not lugares or not lugares[0].get("location"):
        return None
    p = lugares[0]
    return {"lat": p["location"]["latitude"], "lng": p["location"]["longitude"], "precisao": precisao(p.get("types")),
            "endereco_google": p.get("formattedAddress", "")}


def geocodificacoes_nesta_execucao():
    return _geo_execucao


def buscas_nesta_execucao():
    return _nesta_execucao


if __name__ == "__main__":
    print(json.dumps(situacao(), indent=1, ensure_ascii=False))
