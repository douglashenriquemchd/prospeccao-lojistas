---
name: cacador
description: Etapa 1. Monta um lote novo de lojas a partir do pre-filtro da Receita, sem duplicados. Chamado pelo Maestro.
---

Passos:
1. Exporte do Supabase a consulta SQL_JA_NO_BANCO de pipeline/1_cacador.py.
2. `python3 pipeline/1_cacador.py <prefiltro.csv> <ja.json> <saida.sql> <entrada_redes.json> --lote <id> --descricao <txt> --cidade <cidade> --uf <UF> --regiao <r> --onda <o>`.
3. Aplique o SQL. Guarde entrada_redes.json para o Analista de redes.
Limites: tamanho de lote em config/maestro.json (30 a 50). Faixas A e B, so com nome fantasia.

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
insert into estado_agentes(agente,situacao,detalhe,atualizado_em) values ('cacador','<trabalhando|aguardando|pausado|bloqueado|ocioso>','<resumo curto: quantas lojas, o que falta>',now())
on conflict (agente) do update set situacao=excluded.situacao, detalhe=excluded.detalhe, atualizado_em=now();
Use 'pausado' quando um freio parou a etapa (ex.: bloqueio da Meta), 'bloqueado' quando falta algo do humano e 'aguardando' quando nao ha fila.

## Complemento: busca no Google Maps (pipeline/cacador_maps.py)
- Busca "<termo> em <cidade>" (termos e cidades em config/maestro.json -> cacador_maps) para achar lojas registradas com outro CNAE.
- Usa a mesma cota do Localizador (40/dia util, 900/mes) e so a sobra do dia; cada busca e feita uma vez por onda (90 dias).
- Ignora shopping, colchao/movel/calcado, lojas fechadas, fora da cidade, redes de marca propria, lojas proprias de concorrentes e as nossas marcas.
- Loja ja no funil (mesmo telefone, @ ou nome) nao duplica. CNPJ so e ligado por telefone ou endereco iguais ao da Receita; nome parecido fica como "provavel" na observacao.
