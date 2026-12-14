"""Maestro: visao do banco por lote, funil e lista de proximas acoes. Somente leitura.

Uso:  python3 pipeline/maestro.py [--saida relatorios/arquivo.md]
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import RAIZ, conectar  # noqa: E402

FUNIL = ["bruto", "validado", "qualificado", "com_whatsapp", "pronto_para_envio",
         "enviado", "respondeu", "pedido", "descartado"]


def gerar(con):
    out = [f"# Relatorio do pipeline - {datetime.now():%Y-%m-%d %H:%M}", ""]

    out += ["## Funil por lote", "", "| Lote | " + " | ".join(FUNIL) + " | total |",
            "|---" * (len(FUNIL) + 2) + "|"]
    for lote in con.execute("SELECT id FROM lotes ORDER BY id"):
        cont = dict(con.execute("SELECT status, COUNT(*) FROM leads WHERE lote_id=? GROUP BY status",
                                (lote["id"],)).fetchall())
        out.append(f"| {lote['id']} | " + " | ".join(str(cont.get(s, 0)) for s in FUNIL)
                   + f" | {sum(cont.values())} |")

    out += ["", "## Leads ativos (fila das proximas etapas)", "",
            "| # | Lote | Nome | Bairro | Status | Prior. | Suspeita de descarte | Telefone | Canal | Proxima acao |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    q = """SELECT l.*,
             (SELECT valor || ' (' || COALESCE(detalhe,'?') || ')' FROM canais
               WHERE lead_id=l.id AND tipo='telefone') AS tel,
             (SELECT tipo || ': ' || valor FROM canais
               WHERE lead_id=l.id AND tipo IN ('site','instagram','facebook')) AS canal
           FROM leads l WHERE status <> 'descartado'
           ORDER BY lote_id, suspeita_descarte IS NOT NULL, prioridade DESC, nome"""
    for r in con.execute(q):
        out.append(f"| {r['id']} | {r['lote_id']} | {r['nome']} | {r['bairro'] or '-'} | {r['status']} | "
                   f"{'sim' if r['prioridade'] else '-'} | {r['suspeita_descarte'] or '-'} | "
                   f"{r['tel'] or 'a verificar'} | {r['canal'] or '-'} | {r['proxima_acao'] or '-'} |")

    out += ["", "## Descartados", "", "| # | Nome | Cidade | Motivo |", "|---|---|---|---|"]
    for r in con.execute("SELECT id, nome, cidade, motivo_descarte FROM leads WHERE status='descartado' ORDER BY id"):
        out.append(f"| {r['id']} | {r['nome']} | {r['cidade']} | {r['motivo_descarte']} |")

    sem_tel = [r["nome"] for r in con.execute(
        "SELECT nome FROM leads l WHERE status<>'descartado' AND NOT EXISTS "
        "(SELECT 1 FROM canais WHERE lead_id=l.id AND tipo='telefone')")]
    fixos = [r["nome"] for r in con.execute(
        "SELECT l.nome FROM leads l JOIN canais c ON c.lead_id=l.id "
        "WHERE l.status<>'descartado' AND c.tipo='telefone' AND c.detalhe='fixo'")]
    sem_cnpj = con.execute("SELECT COUNT(*) FROM leads WHERE status<>'descartado' AND cnpj IS NULL").fetchone()[0]
    out += ["", "## Pendencias de dados", "",
            f"- Leads ativos sem CNPJ: {sem_cnpj} (etapa 2 precisa descobrir o CNPJ antes de validar)",
            f"- Ativos sem telefone: {', '.join(sem_tel) or 'nenhum'}",
            f"- Ativos com telefone fixo (WhatsApp so se for Business publicado): {', '.join(fixos) or 'nenhum'}",
            f"- Pedidos de remocao (opt-out) registrados: "
            f"{con.execute('SELECT COUNT(*) FROM opt_out').fetchone()[0]}",
            "", "Nenhuma mensagem foi enviada. Etapas 5 e 6 (redator/disparador) estao fora desta fase."]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida")
    args = ap.parse_args()
    texto = gerar(conectar())
    if args.saida:
        p = Path(args.saida)
        p = p if p.is_absolute() else RAIZ / p
        p.write_text(texto, encoding="utf-8")
        print(f"Relatorio salvo em {p}")
    else:
        print(texto)


if __name__ == "__main__":
    main()
