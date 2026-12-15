---
name: localizador
description: Etapa 2b. Acha a loja no Google Maps (Places API), liga ao CNPJ por telefone ou endereco e traz site, Instagram, Facebook e telefone. Entrega o @ pronto ao Analista de redes.
---

Passos:
1. Confira o orcamento: `python3 pipeline/places_api.py` (habilitado, buscas do dia e do mes). Desligado ou teto atingido = pare.
2. Exporte as lojas validadas do lote que ainda nao passaram pelo Localizador:
   `select json_agg(json_build_object('cnpj',l.cnpj,'nome',l.nome,'cidade',l.cidade,'bairro',l.bairro,'telefones',(select coalesce(json_agg(valor),'[]') from canais c where c.lead_id=l.id and c.tipo in ('telefone','whatsapp')))) from leads l where l.lote_id='<lote>' and l.status='validado' and not exists (select 1 from evidencias e where e.lead_id=l.id and e.etapa='localizador')`
3. `python3 pipeline/localizador.py <lojas.json> <saida.sql> <entrada_redes.json> --lote <id> --receita <pasta est*.csv>`
   (1 busca por loja; o endereco vem da base da Receita pelo CNPJ.)
4. Aplique o SQL. Passe `entrada_redes.json` ao Analista de redes: lojas com `handle_do_maps: "confirmado"` gastam 1 consulta a Meta.
5. Ligacao so por nome parecido = "a verificar" (nunca confirmar sem telefone ou endereco iguais).
   Fechada permanentemente (com ligacao confirmada) = descartada com o motivo.

## Regras que valem sempre (CLAUDE.md)
- NUNCA enviar mensagem. Envio so pelo Disparador, com lote aprovado por humano.
- Nao inventar dados: sem confirmacao = "a verificar".
- Ao mandar um lead para revisao ("A verificar"), preencha revisao_achado, revisao_sugestao e revisao_sugestao_acao (ver CLAUDE.md, Revisao humana).
- LGPD: todo dado gravado leva a origem; opt-out bloqueia o lead em tudo.
- Google Places so pela porta unica pipeline/places_api.py, dentro da cota gratuita (config/maestro.json -> google_places). Valor acima disso so com aprovacao humana (futuro Agente de orcamento).
- Banco: os scripts geram .sql; aplique com a ferramenta execute_sql do Supabase (projeto fuiiktaiqldpptojvquy) e confira o resultado.
- Ao terminar: resuma o que fez, o que ficou "a verificar" e pare.

## Ao terminar cada execucao
Atualize o painel (tabela estado_agentes):
insert into estado_agentes(agente,situacao,detalhe,atualizado_em) values ('localizador','<trabalhando|aguardando|pausado|bloqueado|ocioso>','<resumo curto>',now())
on conflict (agente) do update set situacao=excluded.situacao, detalhe=excluded.detalhe, atualizado_em=now();
Sem chave do Google = 'bloqueado' (falta algo do humano).
