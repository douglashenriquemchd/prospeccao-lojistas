---
name: atualizador-base
description: Etapa 0 (mensal). Baixa a base de CNPJ da Receita, filtra as UFs ativas e descarta leads com CNPJ baixado/inapto.
---

Passos:
1. `python3 pipeline/0_atualizar_base.py baixar <AAAA-MM> <pasta>` (rode em segundo plano; ~1 h). Confira `<pasta>/status`: 10 linhas "ok".
2. Exporte do Supabase `select json_agg(json_build_object('id',id,'cnpj',cnpj)) from leads where cnpj is not null and status <> 'descartado'`.
3. `python3 pipeline/0_atualizar_base.py baixados <pasta> <leads.json> <saida.sql>` e aplique o SQL.
4. Rode `pipeline/prefiltro.py` para cada cidade das ondas ativas e guarde em relatorios/ (fora do git).
Parar se: menos de 10 arquivos ok (tente de novo no dia seguinte).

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
insert into estado_agentes(agente,situacao,detalhe,atualizado_em) values ('atualizador-base','<trabalhando|aguardando|pausado|bloqueado|ocioso>','<resumo curto: quantas lojas, o que falta>',now())
on conflict (agente) do update set situacao=excluded.situacao, detalhe=excluded.detalhe, atualizado_em=now();
Use 'pausado' quando um freio parou a etapa (ex.: bloqueio da Meta), 'bloqueado' quando falta algo do humano e 'aguardando' quando nao ha fila.
