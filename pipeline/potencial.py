"""Potencial da loja a partir do cadastro do CNPJ (BrasilAPI / Receita).

Nao existe faturamento publico. O que a Receita publica e o porte, que e uma faixa legal de faturamento:
  MEI ate R$ 81 mil/ano | ME (micro) ate R$ 360 mil | EPP ate R$ 4,8 milhoes | DEMAIS = nao se enquadrou como ME/EPP
  (pode ser maior, ou so nao fez a declaracao). O porte e declarado pela propria empresa: e um indicio, nao o faturamento.
Regra (fixa e auditavel):
  pontos do porte: MEI 0, ME 1, EPP 2, DEMAIS 2
  +1 se a empresa tem 5 anos ou mais; +1 se o capital social e de R$ 50 mil ou mais
  0-1 = baixo, 2 = medio, 3+ = alto.
O Analista de redes pode somar sinais do Instagram depois (seguidores, ponto em shopping).

Uso avulso (completa leads ja validados):
  python3 pipeline/potencial.py <entrada.json> <saida.sql>   entrada: [{"lead_id", "cnpj"}]
"""
import json, re, sys, time, urllib.request
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sql import Lote

FAIXA = {"MEI": "MEI (faturamento ate R$ 81 mil/ano)", "ME": "Microempresa (ate R$ 360 mil/ano)",
         "EPP": "Empresa de pequeno porte (ate R$ 4,8 milhoes/ano)", "DEMAIS": "Porte \"demais\" (nao se declarou ME/EPP: pode ser maior ou so nao declarou)"}


def porte_de(d):
    if d.get("opcao_pelo_mei"):
        return "MEI"
    p = (d.get("porte") or d.get("descricao_porte") or "").upper()
    if "MICRO" in p or d.get("codigo_porte") == 1:
        return "ME"
    if "PEQUENO" in p or d.get("codigo_porte") == 3:
        return "EPP"
    if "DEMAIS" in p or d.get("codigo_porte") == 5:
        return "DEMAIS"
    return None


def calcular(d, hoje=None):
    """-> campos para leads (porte, capital_social, abertura, simples_mei, potencial, potencial_motivo)."""
    hoje = hoje or date.today()
    porte = porte_de(d)
    cap = d.get("capital_social")
    ab = d.get("data_inicio_atividade")
    anos = (hoje - date.fromisoformat(ab)).days // 365 if ab else None
    pts = {"MEI": 0, "ME": 1, "EPP": 2, "DEMAIS": 2}.get(porte, 1)
    motivo = [FAIXA.get(porte, "porte nao informado")]
    if anos is not None:
        motivo.append(f"{anos} anos de empresa")
        if anos >= 5:
            pts += 1
    if cap:
        motivo.append(f"capital social R$ {cap:,.0f}".replace(",", "."))
        if cap >= 50000:
            pts += 1
    regime = "MEI" if d.get("opcao_pelo_mei") else ("Simples" if d.get("opcao_pelo_simples") else
                                                    ("fora do Simples" if d.get("opcao_pelo_simples") is False else None))
    return {"porte": porte, "capital_social": cap, "abertura": ab, "simples_mei": regime,
            "potencial": "alto" if pts >= 3 else "medio" if pts == 2 else "baixo",
            "potencial_motivo": "; ".join(motivo)[:250]}


def main(entrada, saida):
    sql, resumo, n = Lote("validador_cnpj"), {"potencial": {}, "falha": 0}, 0
    for it in json.load(open(entrada, encoding="utf-8")):
        cnpj = re.sub(r"\D", "", it["cnpj"])
        try:
            n += 1
            req = urllib.request.Request(f"https://brasilapi.com.br/api/cnpj/v1/{cnpj}", headers={"User-Agent": "prospeccao-lojistas"})
            d = json.loads(urllib.request.urlopen(req, timeout=30).read())
        except Exception as e:
            resumo["falha"] += 1; print(cnpj, "falhou", e); time.sleep(2); continue
        c = calcular(d)
        sql.atualizar(c, lead_id=it["lead_id"])
        sql.evidencia("potencial", f"{c['potencial']}: {c['potencial_motivo']}",
                      f"BrasilAPI (dados da Receita Federal), {date.today().isoformat()}", lead_id=it["lead_id"])
        resumo["potencial"][c["potencial"]] = resumo["potencial"].get(c["potencial"], 0) + 1
        print(f"{cnpj} {c['porte'] or '-':6} {c['potencial']:6} {c['potencial_motivo']}")
        time.sleep(1.2)
    resumo["mensagens_enviadas"] = 0
    sql.execucao(None, resumo, consumo={"brasilapi": n})
    sql.salvar(saida)
    print(json.dumps(resumo, ensure_ascii=False))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
