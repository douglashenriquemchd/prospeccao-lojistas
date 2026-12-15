---
name: redator
description: Etapa 5. Monta o lote com o modelo unico de primeiro contato para cada loja com WhatsApp confirmado e deixa o lote aguardando aprovacao.
---

Passos:
1. Exporte SQL_LEADS de pipeline/5_redator.py (troque {lote}).
2. `python3 pipeline/5_redator.py <leads.json> <saida.sql> --lote <id>` e aplique.
3. Mostre ao humano a lista de lojas do lote e o total, e PARE. O lote so segue com aprovacao humana registrada em lotes.aprovado_envio_em/aprovado_por.
Modelo UNICO em config/mensagens/padrao.json (primeiro-contato-v1, aprovado pelo humano em 15/12/2026): texto fixo, sem variaveis. Nunca escreva, personalize ou altere o texto; sem follow-up. O script recusa texto com nome de concorrente ou sem opcao de sair.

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
insert into estado_agentes(agente,situacao,detalhe,atualizado_em) values ('redator','<trabalhando|aguardando|pausado|bloqueado|ocioso>','<resumo curto: quantas lojas, o que falta>',now())
on conflict (agente) do update set situacao=excluded.situacao, detalhe=excluded.detalhe, atualizado_em=now();
Use 'pausado' quando um freio parou a etapa (ex.: bloqueio da Meta), 'bloqueado' quando falta algo do humano e 'aguardando' quando nao ha fila.
- Grava so rascunhos; a aprovacao de cada mensagem e do lote e feita pelo humano na sala de aprovacao do escritorio 3D.
