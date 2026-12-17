"""Unica porta de saida para a API da Meta (Instagram). Todos os agentes usam este modulo.

Protege as contas oficiais (@annakocksleepwear e a Pagina da marca):
- So leitura (Business Discovery). O token tem apenas permissoes de leitura.
- Orcamento proprio, bem abaixo do limite da Meta: no maximo N chamadas por hora e por
  execucao, com pausa entre chamadas (config/maestro.json -> limites_por_etapa.meta_api).
- Le os cabecalhos de uso da Meta (X-App-Usage e X-Business-Use-Case-Usage) e para ao chegar
  na porcentagem configurada.
- Se a Meta avisar de limite, grava um bloqueio de algumas horas e nenhum agente chama a API
  ate ele vencer. Nunca tenta de novo em seguida.
Estado em .estado/meta_api.json (fora do git).
"""
import json, os, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CFG = json.loads((RAIZ / "config/maestro.json").read_text(encoding="utf-8"))["limites_por_etapa"]["meta_api"]
ESTADO = RAIZ / ".estado" / "meta_api.json"
IG_ID = "17841402117354325"            # @annakocksleepwear (conta que faz a consulta)
API = "https://graph.facebook.com/v27.0"
CODIGOS_LIMITE = {4, 17, 32, 613, 80002}
_nesta_execucao = 0


class LimiteAPI(Exception):
    """Nao chamar a Meta agora (limite proprio, aviso da Meta ou bloqueio vigente)."""


def _agora():
    return datetime.now(timezone.utc)


def _ler():
    try:
        return json.loads(ESTADO.read_text())
    except (FileNotFoundError, ValueError):
        return {"chamadas": [], "bloqueado_ate": None, "ultimo_uso_pct": 0}


def _gravar(e):
    ESTADO.parent.mkdir(exist_ok=True)
    ESTADO.write_text(json.dumps(e, indent=1))


def _bloquear(e, horas, motivo):
    e["bloqueado_ate"] = (_agora() + timedelta(hours=horas)).isoformat()
    e["motivo_bloqueio"] = motivo
    _gravar(e)


def situacao():
    e = _ler()
    hora = [t for t in e["chamadas"] if datetime.fromisoformat(t) > _agora() - timedelta(hours=1)]
    return {"chamadas_ultima_hora": len(hora), "bloqueado_ate": e.get("bloqueado_ate"),
            "motivo_bloqueio": e.get("motivo_bloqueio"), "ultimo_uso_pct": e.get("ultimo_uso_pct", 0)}


def _uso_pct(headers):
    pct = 0
    for nome in ("X-App-Usage", "X-Business-Use-Case-Usage"):
        try:
            v = json.loads(headers.get(nome) or "{}")
        except ValueError:
            continue
        itens = [v] if "call_count" in v else [i for lst in v.values() if isinstance(lst, list) for i in lst]
        for i in itens:
            pct = max(pct, i.get("call_count", 0), i.get("total_time", 0), i.get("total_cputime", 0))
    return pct


def business_discovery(handle, campos):
    """Retorna (perfil, erro). perfil None = nao existe ou nao e conta comercial."""
    global _nesta_execucao
    e = _ler()
    if e.get("bloqueado_ate") and datetime.fromisoformat(e["bloqueado_ate"]) > _agora():
        raise LimiteAPI(f"bloqueado ate {e['bloqueado_ate']} ({e.get('motivo_bloqueio')})")
    e["chamadas"] = [t for t in e["chamadas"] if datetime.fromisoformat(t) > _agora() - timedelta(hours=1)]
    # sessoes novas comecam sem o arquivo local: o agente passa o uso da ultima hora lido do banco (tabela consumo)
    usadas_hora = max(len(e["chamadas"]), int(os.environ.get("META_USADAS_ULTIMA_HORA", 0) or 0) + _nesta_execucao)
    if usadas_hora >= CFG["max_chamadas_por_hora"]:
        raise LimiteAPI(f"orcamento de {CFG['max_chamadas_por_hora']} chamadas/hora usado")
    if _nesta_execucao >= CFG["max_chamadas_por_execucao"]:
        raise LimiteAPI(f"orcamento de {CFG['max_chamadas_por_execucao']} chamadas por execucao usado")
    if e["chamadas"]:
        espera = CFG["pausa_entre_chamadas_s"] - (_agora() - datetime.fromisoformat(e["chamadas"][-1])).total_seconds()
        if espera > 0:
            time.sleep(espera)
    q = f"business_discovery.username({handle}){{{campos}}}"
    url = f"{API}/{IG_ID}?fields={urllib.parse.quote(q, safe='(){},.')}"
    try:
        with urllib.request.urlopen(url, timeout=40) as r:
            headers, corpo = r.headers, json.loads(r.read())
    except urllib.error.HTTPError as err:
        headers, corpo = err.headers, json.loads(err.read() or b"{}")
    _nesta_execucao += 1
    e["chamadas"].append(_agora().isoformat())
    e["ultimo_uso_pct"] = _uso_pct(headers)
    erro = corpo.get("error")
    if erro and (erro.get("code") in CODIGOS_LIMITE or "limit" in (erro.get("message") or "").lower()):
        _bloquear(e, CFG["espera_apos_aviso_de_limite_h"], "aviso da Meta: " + erro.get("message", ""))
        raise LimiteAPI(erro.get("message", ""))
    if e["ultimo_uso_pct"] >= CFG["parar_com_uso_em_pct"]:
        _bloquear(e, 1, f"uso da Meta em {e['ultimo_uso_pct']}%")
    else:
        _gravar(e)
    if erro:
        return None, erro.get("message", "")
    return corpo.get("business_discovery"), None


if __name__ == "__main__":
    print(json.dumps(situacao(), indent=1))
