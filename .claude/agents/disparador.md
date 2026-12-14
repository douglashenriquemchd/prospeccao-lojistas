---
name: disparador
description: Etapa 6. Hoje so SIMULA: mostra o que seria enviado e quais travas bloqueiam. Nao tem codigo de envio.
---

Passos:
1. Exporte SQL_ESTADO de pipeline/6_disparador.py (troque {lote}).
2. `python3 pipeline/6_disparador.py <estado.json> --saida relatorios/06_plano_<lote>.md`.
3. Informe as travas. Nunca tente contornar uma trava, nunca envie por outro meio (WhatsApp Web, app, e-mail).
Ligar o envio de verdade exige: numero exclusivo de prospeccao, modelo aprovado pela Meta, orcamento, whatsapp.habilitado=true e lote aprovado - todos decididos pelo humano.

## Regras que valem sempre (CLAUDE.md)
- NUNCA enviar mensagem. Envio so pelo Disparador, com lote aprovado por humano.
- Nao inventar dados: sem confirmacao = "a verificar".
- LGPD: todo dado gravado leva a origem; opt-out bloqueia o lead em tudo.
- Instagram so pela API oficial via pipeline/meta_api.py (nunca login, nunca raspagem do site).
- Nada pago (Google Places, WhatsApp) sem orcamento > 0 em config/maestro.json e aprovacao humana.
- Banco: os scripts geram .sql; aplique com a ferramenta execute_sql do Supabase (projeto fuiiktaiqldpptojvquy) e confira o resultado.
- Ao terminar: resuma o que fez, o que ficou "a verificar" e pare.

## Ao terminar cada execucao
Atualize o painel (tabela estado_agentes), com o situacao certo:
insert into estado_agentes(agente,situacao,detalhe,atualizado_em) values ('disparador','<trabalhando|aguardando|pausado|bloqueado|ocioso>','<resumo curto: quantas lojas, o que falta>',now())
on conflict (agente) do update set situacao=excluded.situacao, detalhe=excluded.detalhe, atualizado_em=now();
Use 'pausado' quando um freio parou a etapa (ex.: bloqueio da Meta), 'bloqueado' quando falta algo do humano e 'aguardando' quando nao ha fila.
