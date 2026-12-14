"""Etapa 4 - Cacador de WhatsApp.

Uso: python3 pipeline/4_whatsapp.py <fichas.json> <saida.sql> [--receita prefiltro.csv] [--lote LOTE]
Procura numeros publicados pela propria loja: link wa.me / api.whatsapp.com no site ou na bio,
e celulares escritos na bio. Regras (CLAUDE.md):
  - numero publicado pela loja com link de WhatsApp -> 'confirmado' -> status com_whatsapp
  - celular escrito na bio sem link, ou celular do cadastro da Receita -> 'provavel'
  - fixo nunca vira WhatsApp
Nunca testa numero por envio. So leitura do que ja foi coletado.
"""
import csv, json, re, sys
from datetime import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sql import Lote

LINK = re.compile(r"(?:wa\.me/|api\.whatsapp\.com/send\?phone=|whatsapp\.com/send\?phone=)\+?(\d{10,13})", re.I)
FONE = re.compile(r"(?:\+?55\s*)?\(?(\d{2})\)?\s*(9\s?\d{4})[\s.-]?(\d{4})")


def e164(ddd, numero):
    n = re.sub(r"\D", "", numero)
    return f"+55{ddd}{n}" if len(n) == 9 and n[0] == "9" else None


def normalizar_link(d):
    d = re.sub(r"\D", "", d)
    if d.startswith("55") and len(d) in (12, 13):
        d = d[2:]
    return e164(d[:2], d[2:]) if len(d) == 11 else None


def main(fichas, saida, receita=None, lote_id=None):
    tel_receita = {}
    if receita:
        for r in csv.DictReader(open(receita, encoding="utf-8")):
            t = re.sub(r"\D", "", r.get("telefone", "")).lstrip("0")
            if len(t) == 10 and t[2] in "6789":      # cadastro antigo: celular sem o 9 inicial
                t = t[:2] + "9" + t[2:]
            if len(t) == 11 and t[2] == "9":
                tel_receita[r["cnpj"]] = e164(t[:2], t[2:])
    hoje = datetime.now().strftime("%Y-%m-%d")
    sql, resumo = Lote("cacador_whatsapp"), {"confirmado": 0, "provavel": 0, "sem_numero": 0}
    for f in json.load(open(fichas, encoding="utf-8")):
        ref = {"lead_id": f["lead_id"]} if f.get("lead_id") else {"cnpj": f["cnpj"]}
        achados = []
        for origem, texto in (("site do Instagram", f.get("site") or ""), ("bio do Instagram", f.get("bio") or "")):
            for m in LINK.finditer(texto):
                n = normalizar_link(m.group(1))
                if n: achados.append((n, "confirmado", f"link de WhatsApp na {origem} {f.get('instagram')}", m.group(0)))
            if origem == "bio do Instagram":
                for m in FONE.finditer(texto):
                    n = e164(m.group(1), m.group(2) + m.group(3))
                    if n and n not in [a[0] for a in achados]:
                        achados.append((n, "provavel", f"celular escrito na bio {f.get('instagram')} (sem link de WhatsApp)", m.group(0)))
        if not achados and tel_receita.get(f.get("cnpj")):
            achados.append((tel_receita[f["cnpj"]], "provavel", "celular do cadastro do CNPJ na Receita Federal", None))
        if not achados:
            resumo["sem_numero"] += 1; continue
        melhor = sorted(achados, key=lambda a: a[1] != "confirmado")[0]
        for n, verif, origem, original in achados:
            sql.canal("whatsapp", n, f"{origem}, lido em {hoje}", verif, detalhe="celular", original=original, **ref)
        if melhor[1] == "confirmado":
            sql.atualizar({"whatsapp_status": "confirmado", "status": "com_whatsapp",
                           "proxima_acao": "Etapa 5: mensagem (envio so apos aprovacao do lote)"}, so_se_status=["qualificado"], **ref)
            resumo["confirmado"] += 1
        else:
            sql.atualizar({"whatsapp_status": "provavel"}, **ref)
            resumo["provavel"] += 1
        print(f"{f['nome'][:30]:30} {melhor[0]} ({melhor[1]})")
    resumo["mensagens_enviadas"] = 0
    sql.execucao(lote_id, resumo)
    sql.salvar(saida)
    print(json.dumps(resumo, ensure_ascii=False))


if __name__ == "__main__":
    a = sys.argv[1:]
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    main(a[0], a[1], opt("--receita"), opt("--lote"))
