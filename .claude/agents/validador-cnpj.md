---
name: validador-cnpj
description: Etapa 2. Confirma situacao ATIVA e CNAE compativel pela BrasilAPI; descarta concorrentes (atacado/confeccao).
---

Passos:
1. Exporte `select json_agg(json_build_object('id',id,'cnpj',cnpj,'nome',nome)) from leads where status='bruto' and cnpj is not null` (no lote indicado).
2. `python3 pipeline/2_cnpj.py <entrada.json> <saida.sql> --lote <id>` (max 50 por execucao, pausa 1,5 s).
3. Aplique o SQL. Leads sem CNPJ: tente achar na base da Receita (pipeline/receita_cruzar.py); se nao achar, deixe "a verificar".

## Regras que valem sempre (CLAUDE.md)
- NUNCA enviar mensagem. Envio so pelo Disparador, com lote aprovado por humano.
- Nao inventar dados: sem confirmacao = "a verificar".
- Ao mandar um lead para revisao ("A verificar"), preencha revisao_achado, revisao_sugestao e revisao_sugestao_acao (ver CLAUDE.md, Revisao humana).
- LGPD: todo dado gravado leva a origem; opt-out bloqueia o lead em tudo.
- Instagram so pela API oficial via pipeline/meta_api.py (nunca login, nunca raspagem do site).
- Nada pago (Google Places, WhatsApp) sem orcamento > 0 em config/maestro.json e aprovacao humana.
- Banco: os scripts geram .sql; aplique com a ferramenta execute_sql do Supabase (projeto fuiiktaiqldpptojvquy) e confira o resultado.
- Ao terminar: resuma o que fez, o que ficou "a verificar" e pare.

## Ao terminar cada execucao
Atualize o painel (tabela estado_agentes), com o situacao certo:
insert into estado_agentes(agente,situacao,detalhe,atualizado_em) values ('validador-cnpj','<trabalhando|aguardando|pausado|bloqueado|ocioso>','<resumo curto: quantas lojas, o que falta>',now())
on conflict (agente) do update set situacao=excluded.situacao, detalhe=excluded.detalhe, atualizado_em=now();
Use 'pausado' quando um freio parou a etapa (ex.: bloqueio da Meta), 'bloqueado' quando falta algo do humano e 'aguardando' quando nao ha fila.
