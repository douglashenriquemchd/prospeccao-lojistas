"""Etapa 2 - Validador de CNPJ.

Uso: python3 pipeline/2_cnpj.py <entrada.json> <saida.sql> [--lote LOTE]
  entrada: lista de {"cnpj"} ou {"lead_id", "cnpj"} (leads 'bruto' do lote).
Para cada CNPJ: confere o digito verificador (offline), consulta a BrasilAPI (situacao, CNAEs)
e decide:
  - ATIVA + CNAE de varejo de vestuario e sem CNAE de atacado/confeccao -> 'validado'
  - CNAE de atacado/confeccao (principal ou secundario) -> 'descartado' (concorrente)
  - situacao diferente de ATIVA -> 'descartado' (empresa baixada/inapta/suspensa)
  - falha na consulta -> fica como esta, com evidencia "a verificar"
Grava o SQL (o agente executa pelo Supabase). Nao envia nada a ninguem.
"""
import json, re, sys, time, urllib.error, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sql import Lote
from potencial import calcular as potencial
from comum import normalizar_texto

RAIZ = Path(__file__).resolve().parent.parent
ICP = json.loads((RAIZ / "config/icp.json").read_text(encoding="utf-8"))
LIM = json.loads((RAIZ / "config/maestro.json").read_text(encoding="utf-8"))["limites_por_etapa"]["validador_cnpj"]
EXCL = tuple(ICP["sinais_cadastro"]["excluir_cnaes_secundarios"]["prefixos"])
COMPAT = tuple(ICP["cnae_compativel_prefixos"]["lista"])
FORA = set(ICP.get("fora_do_ramo", {}).get("palavras", []))
FONTE = "BrasilAPI (dados da Receita Federal), consultado em {data}"


def dv_ok(cnpj):
    c = re.sub(r"\D", "", cnpj or "")
    if len(c) != 14 or len(set(c)) == 1:
        return False
    def dig(base, pesos):
        s = sum(int(a) * b for a, b in zip(base, pesos)) % 11
        return "0" if s < 2 else str(11 - s)
    p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    d1 = dig(c[:12], p1)
    d2 = dig(c[:12] + d1, [6] + p1)
    return c[12:] == d1 + d2


def consultar(cnpj):
    req = urllib.request.Request(f"https://brasilapi.com.br/api/cnpj/v1/{cnpj}",
                                 headers={"User-Agent": "prospeccao-pipeline/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read())


def decidir(d):
    situacao = (d.get("descricao_situacao_cadastral") or "").upper()
    principal = str(d.get("cnae_fiscal") or "")
    secund = [str(x.get("codigo")) for x in d.get("cnaes_secundarios") or [] if x.get("codigo")]
    if situacao != "ATIVA":
        return "descartado", f"CNPJ com situacao {situacao or 'desconhecida'} na Receita", principal, False
    razao = normalizar_texto(d.get("razao_social") or "")
    ramo = sorted(set(razao.split()) & FORA)
    if ramo:
        return "descartado", f"Fora do perfil: razao social indica outro ramo ({', '.join(ramo)})", principal, False
    concorrente = [c for c in [principal] + secund if c.startswith(EXCL)]
    if concorrente:
        return "descartado", f"CNAE de atacado/confeccao ({', '.join(concorrente)}): concorrente ou marca propria", principal, False
    compat = principal.startswith(COMPAT) or any(c.startswith(COMPAT) for c in secund)
    if not compat:
        return "a verificar", f"CNAE principal {principal} nao e de varejo de vestuario", principal, False
    return "validado", None, principal, True


def main(entrada, saida, lote_id=None):
    itens = json.load(open(entrada, encoding="utf-8"))[: LIM["por_execucao"]]
    hoje = time.strftime("%Y-%m-%d")
    sql, resumo = Lote("validador_cnpj"), {"validado": 0, "descartado": 0, "a_verificar": 0, "falha": 0}
    chamadas = 0
    for it in itens:
        cnpj = re.sub(r"\D", "", it["cnpj"])
        ref = {"lead_id": it.get("lead_id")} if it.get("lead_id") else {"cnpj": cnpj}
        if not dv_ok(cnpj):
            sql.evidencia("cnpj", f"{cnpj}: digito verificador invalido", "calculo local", **ref)
            resumo["a_verificar"] += 1
            continue
        try:
            chamadas += 1
            d = consultar(cnpj)
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            sql.evidencia("cnpj", f"{cnpj}: consulta falhou ({e}); a verificar", "BrasilAPI", **ref)
            resumo["falha"] += 1
            time.sleep(2)
            continue
        status, motivo, cnae, compat = decidir(d)
        fonte = FONTE.format(data=hoje)
        sql.evidencia("cnpj", f"{cnpj} {d.get('razao_social','')} / {d.get('nome_fantasia','')}: "
                      f"{d.get('descricao_situacao_cadastral')}, CNAE {cnae}, {d.get('municipio')}-{d.get('uf')}", fonte, **ref)
        campos = {"cnpj": cnpj, "cnpj_situacao": d.get("descricao_situacao_cadastral"),
                  "cnae_principal": cnae, "cnae_compativel": compat}
        pot = potencial(d)     # porte da Receita (faixa legal de faturamento), tempo de empresa e capital
        campos.update(pot)
        sql.evidencia("potencial", f"{pot['potencial']}: {pot['potencial_motivo']}", fonte, **ref)
        if status == "validado":
            campos["status"] = "validado"; resumo["validado"] += 1
        elif status == "descartado":
            campos.update(status="descartado", motivo_descarte=motivo); resumo["descartado"] += 1
        else:
            campos["proxima_acao"] = "A verificar: " + motivo; resumo["a_verificar"] += 1
        sql.atualizar(campos, so_se_status=["bruto", "validado"], **ref)
        print(f"{cnpj} -> {status} {motivo or ''}")
        time.sleep(1.5)
    resumo["mensagens_enviadas"] = 0
    sql.execucao(lote_id, resumo, consumo={"brasilapi": chamadas})
    sql.salvar(saida)
    print(json.dumps(resumo, ensure_ascii=False))


if __name__ == "__main__":
    a = sys.argv[1:]
    lote = a[a.index("--lote") + 1] if "--lote" in a else None
    main(a[0], a[1], lote)
