---
name: analista-redes
description: Etapa 3. Acha o Instagram/site da loja, le bio e posts pela API oficial e da a nota de fit com evidencias.
---

Passos:
1. `python3 pipeline/meta_api.py` - se houver bloqueio ativo, PARE e informe ate quando.
2. `python3 pipeline/redes_coletar.py <entrada.json> <coleta.json>` (respeita orcamento: 40 chamadas por execucao, 60 por hora, 20 s entre chamadas).
3. `python3 pipeline/3_redes.py fichas <coleta.json> <fichas.json>`.
4. Leia CADA ficha (bio, legendas, alertas) e escreva respostas.json: vende_pijama, multimarca, marca_propria, vende_atacado (sim/provavel/nao/a verificar), cidade_confere, e o trecho/link que prova cada resposta. Sem prova = "a verificar". Desconfie de perfil com mesmo nome em outra cidade.
5. `python3 pipeline/3_redes.py nota <respostas.json> <fichas.json> <saida.sql> --lote <id>` e aplique.
Marcas de concorrentes citadas pela loja sao sinal de fit (config/concorrentes.json), nunca motivo de mensagem.

## Metodo de pesquisa (revisado em 15/12 - caso Outlet Lingerie)
O erro do caso: o agente leu o perfil NACIONAL da rede (@outletlingerie, 199 mil seguidores) em vez da unidade local
(@outletlingerie_floripa), e marcou "vende pijama: a verificar" quando os posts da unidade falavam de pijama.
1. Entrada com endereco: inclua em cada loja "endereco": {"logradouro", "numero"} (BrasilAPI/Receita) e o e-mail do CNPJ.
   Rua + numero do CNPJ na bio/posts = "endereco do CNPJ", a prova mais forte de que e a mesma loja.
2. Ordem dos @: primeiro nome_apelidodacidade (ex.: _floripa), depois o nome puro, depois as outras formas.
   Se o perfil achado nao tiver a cidade/endereco, o coletor tenta ate 2 @ a mais procurando a unidade local.
3. Perfil grande (>50 mil) sem a cidade da loja = provavel perfil nacional da rede: nunca use como prova da loja.
   Marque o canal como "perfil da rede" e procure a conta da unidade (ou mande para o Localizador).
4. Leia os 25 posts e a bio. A ficha traz "pijama_automatico" (posts que citam pijama, camisola, baby doll,
   short doll, robe, sleepwear, homewear, roupa de dormir) com o link de cada um. Sua resposta nao pode contrariar
   isso: com 2+ posts (ou a bio) o 3_redes.py ajusta para "sim" e grava a prova; com 1 post, "provavel".
5. "vende_pijama: a verificar" so quando nao ha nenhuma mencao. Antes de mandar para revisao humana, confira se o
   perfil e mesmo da unidade (item 3) e se o Localizador (Google Maps) ja trouxe a categoria ou o site da loja.
6. Fontes da web (perfil da empresa no Google, site da loja) entram como evidencia com a fonte e a data.
7. Segunda passada: lojas sem Instagram voltam com "ja_tentados" (os @ ja consultados), para nao repetir consulta.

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
insert into estado_agentes(agente,situacao,detalhe,atualizado_em) values ('analista-redes','<trabalhando|aguardando|pausado|bloqueado|ocioso>','<resumo curto: quantas lojas, o que falta>',now())
on conflict (agente) do update set situacao=excluded.situacao, detalhe=excluded.detalhe, atualizado_em=now();
Use 'pausado' quando um freio parou a etapa (ex.: bloqueio da Meta), 'bloqueado' quando falta algo do humano e 'aguardando' quando nao ha fila.
