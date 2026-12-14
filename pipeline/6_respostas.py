"""Etapa 6 (parte 2) - Respostas e pedidos para sair (opt-out).

Uso: python3 pipeline/6_respostas.py <respostas.json> <saida.sql>
  respostas.json: lista de mensagens recebidas no numero de prospeccao, como o provedor do
  WhatsApp entrega (o agente converte): [{"de": "+5548999990000", "texto": "...", "recebida_em": "ISO"}]

Para cada resposta, localiza a ultima mensagem enviada para aquele numero (tabela mensagens) e:
  - pedido para sair (palavras de config/maestro.json -> whatsapp.palavras_opt_out, palavra inteira):
      lead -> 'descartado' (motivo "pediu para sair"), opt_out por telefone, CNPJ e nome+cidade,
      follow-ups pendentes -> 'cancelada'. Nunca mais e contatado, nem em lotes futuros.
  - qualquer outra resposta:
      lead -> 'respondeu', proxima_acao "Atender: passar para humano", follow-ups pendentes ->
      'cancelada' (quem respondeu nao recebe follow-up automatico).
  - numero sem mensagem enviada: so registra na execucao (nao cria lead).
Na duvida, trata como pedido para sair: e o lado seguro para a LGPD.
Nao envia nada a ninguem. Gera SQL idempotente para o agente aplicar no Supabase.
"""
import json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import normalizar_texto, normalizar_telefone, RAIZ
from sql import q

CFG = json.loads((RAIZ / "config/maestro.json").read_text(encoding="utf-8"))["whatsapp"]
PALAVRAS = sorted({normalizar_texto(p) for p in CFG["palavras_opt_out"]}, key=len, reverse=True)
OPT = re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(p) for p in PALAVRAS) + r")(?![a-z0-9])")


def e_opt_out(texto):
    return bool(OPT.search(normalizar_texto(texto or "")))


def main(entrada, saida):
    respostas = json.load(open(entrada, encoding="utf-8"))
    out = ["begin;", "set local pipeline.etapa = 'disparador';"]
    resumo = {"respostas": 0, "opt_out": 0, "para_humano": 0, "numero_invalido": 0, "mensagens_enviadas": 0}
    for r in respostas:
        tel = normalizar_telefone(r.get("de") or "")
        tel = tel[0] if isinstance(tel, tuple) else tel
        if not tel:
            resumo["numero_invalido"] += 1
            continue
        resumo["respostas"] += 1
        quando = r.get("recebida_em") or "now()"
        quando_sql = "now()" if quando == "now()" else q(quando) + "::timestamptz"
        # ultima mensagem enviada para o numero = de qual lead e esta resposta
        msg = (f"(select id from mensagens where para = {q(tel)} and status = 'enviada' "
               f"order by enviada_em desc nulls last, id desc limit 1)")
        lead = f"(select lead_id from mensagens where id = {msg})"
        out.append(f"update mensagens set resposta = {q((r.get('texto') or '')[:2000])}, respondida_em = {quando_sql} "
                   f"where id = {msg};")
        out.append(f"update mensagens set status = 'cancelada', erro = 'cancelada: a loja respondeu' "
                   f"where lead_id = {lead} and status in ('rascunho','aprovada') and sequencia > 0;")
        if e_opt_out(r.get("texto")):
            resumo["opt_out"] += 1
            motivo = f"pediu para sair pelo WhatsApp em {quando[:10] if quando != 'now()' else 'hoje'}"
            out.append(f"update leads set status = 'descartado', motivo_descarte = {q('Pediu para sair (opt-out): nunca contatar')}, "
                       f"proxima_acao = null where id = {lead};")
            out.append(f"insert into opt_out (tipo, valor, motivo) values ('telefone', {q(tel)}, {q(motivo)}) on conflict (tipo, valor) do nothing;")
            out.append(f"insert into opt_out (tipo, valor, motivo) select 'cnpj', cnpj, {q(motivo)} from leads "
                       f"where id = {lead} and cnpj is not null on conflict (tipo, valor) do nothing;")
            out.append(f"insert into opt_out (tipo, valor, motivo) select 'nome_cidade', nome_normalizado || '|' || cidade_normalizada, {q(motivo)} "
                       f"from leads where id = {lead} on conflict (tipo, valor) do nothing;")
            out.append(f"update mensagens set status = 'cancelada', erro = 'cancelada: opt-out' "
                       f"where lead_id = {lead} and status in ('rascunho','aprovada');")
            out.append(f"insert into evidencias (lead_id, etapa, campo, valor, fonte) select {lead}, 'disparador', 'opt_out', "
                       f"{q((r.get('texto') or '')[:300])}, {q('WhatsApp, resposta recebida de ' + tel)} where {lead} is not null;")
        else:
            resumo["para_humano"] += 1
            out.append(f"update leads set status = 'respondeu', proxima_acao = {q('Atender: a loja respondeu, passar para humano')} "
                       f"where id = {lead} and status in ('enviado','respondeu');")
            out.append(f"insert into evidencias (lead_id, etapa, campo, valor, fonte) select {lead}, 'disparador', 'resposta', "
                       f"{q((r.get('texto') or '')[:300])}, {q('WhatsApp, resposta recebida de ' + tel)} where {lead} is not null;")
    out.append(f"insert into execucoes (etapa, lote_id, resumo) values ('disparador', null, {q(json.dumps(resumo, ensure_ascii=False))}::jsonb);")
    out.append("commit;")
    Path(saida).write_text("\n".join(out) + "\n", encoding="utf-8")
    print(json.dumps(resumo, ensure_ascii=False))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
