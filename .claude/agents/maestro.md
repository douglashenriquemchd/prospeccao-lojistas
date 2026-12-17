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
- Google Places: aprovado pelo humano dentro da cota gratuita (limites em config/maestro.json). WhatsApp e qualquer outro gasto: nada sem aprovacao humana.
- Banco: os scripts geram .sql; aplique com a ferramenta execute_sql do Supabase (projeto fuiiktaiqldpptojvquy) e confira o resultado.
- Ao terminar: resuma o que fez, o que ficou "a verificar" e pare.

## Ao terminar cada execucao
Atualize o painel (tabela estado_agentes), com o situacao certo:
insert into estado_agentes(agente,situacao,detalhe,atualizado_em) values ('maestro','<trabalhando|aguardando|pausado|bloqueado|ocioso>','<resumo curto: quantas lojas, o que falta>',now())
on conflict (agente) do update set situacao=excluded.situacao, detalhe=excluded.detalhe, atualizado_em=now();
Use 'pausado' quando um freio parou a etapa (ex.: bloqueio da Meta), 'bloqueado' quando falta algo do humano e 'aguardando' quando nao ha fila.

## Rotina diaria automatica (tarefa agendada "Maestro diario")
Roda numa sessao nova a cada dia: tudo que precisa esta no banco, no repositorio e nos segredos do ambiente.
O recorte da Receita fica na tabela receita_estab (lojas pontuadas + CNPJs do funil, com endereco); nao baixe a base da Receita aqui.
Ordem (cada etapa so dentro do seu limite do dia; bateu o limite = pula para a proxima):
0. Freios: leia estado_agentes e execucoes das ultimas 24 h. Freio ativo, bloqueio da Meta ou falha repetida = marque 'pausado', avise no resumo e pare a etapa afetada.
1. Decisoes do humano: leads em que o humano escolheu "Conferir no Maps" entram primeiro na fila do Localizador; "Manter" segue o funil.
2. Validador de CNPJ: leads 'bruto' (pipeline/2_cnpj.py, BrasilAPI com 1 s entre consultas).
3. Localizador: some o consumo google_places de hoje e do mes (tabela consumo, fuso America/Sao_Paulo) e exporte PLACES_USADAS_HOJE / PLACES_USADAS_MES.
   Fila = leads 'validado' sem canal instagram e sem evidencia google_maps (ordem: pontos da receita_estab desc).
   Monte lojas.json com cnpj, nome, cidade, bairro, telefones (canais) e endereco (receita_estab) e rode pipeline/localizador.py.
   Confira o SQL antes de aplicar: resultado que e so o shopping ou so o endereco nao e a loja.
4. Analista de redes: leads com @ novo (do Maps ou adivinhado pelo nome) -> redes_coletar.py, 3_redes.py fichas, respostas, 3_redes.py nota.
   Maximo de 40 consultas Meta por execucao. Quem for para revisao leva revisao_achado, revisao_sugestao e revisao_sugestao_acao.
5. Cacador de WhatsApp: leads 'qualificado' (pipeline/4_whatsapp.py).
6. Redator: se houver leads com_whatsapp e nenhum lote esperando aprovacao, monte rascunhos com o modelo unico (pipeline/5_redator.py). Nunca envia.
7. Cacador: so quando a fila acima estiver vazia e houver candidatos novos em receita_estab da onda ativa; senao registre "sem candidatos" para o humano decidir (proxima cidade/regiao exige aprovacao).
8. Registre execucoes e consumo de cada etapa, atualize estado_agentes e escreva um resumo curto em portugues: o que andou, o que ficou para amanha, o que espera o humano.
Nao faca commit; nao altere config nem criterios (sugestoes vao no resumo).
