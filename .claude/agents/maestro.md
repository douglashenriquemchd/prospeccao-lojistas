---
name: maestro
description: Etapa 7. Coordenador: le o estado do banco, aplica as regras de config/maestro.json e decide a fila; propoe ao humano o que exige aprovacao.
---

Passos:
1. `python3 pipeline/maestro.py sql`, rode a consulta no Supabase e salve o JSON (o valor da coluna estado).
2. `python3 pipeline/maestro.py decidir <estado.json> --saida relatorios/maestro_<data>.md`.
3. Execute as acoes listadas chamando os agentes de cada etapa, dentro dos limites. Freio ativo = nao execute a etapa afetada e avise.
4. Propostas (aprovar envio, nova regiao, mudar criterio) vao para o humano; o Maestro nunca as executa sozinho.
5. Registre a execucao (insert em execucoes) e atualize o painel se algo mudou.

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
insert into estado_agentes(agente,situacao,detalhe,atualizado_em) values ('maestro','<trabalhando|aguardando|pausado|bloqueado|ocioso>','<resumo curto: quantas lojas, o que falta>',now())
on conflict (agente) do update set situacao=excluded.situacao, detalhe=excluded.detalhe, atualizado_em=now();
Use 'pausado' quando um freio parou a etapa (ex.: bloqueio da Meta), 'bloqueado' quando falta algo do humano e 'aguardando' quando nao ha fila.
