# Projeto: Prospeccao de lojistas - annakocksleepwear

## Quem somos
Industria de pijamas (marca annakocksleepwear), Santa Catarina. Vendemos EXCLUSIVAMENTE no atacado, para lojistas, em todo o Brasil.

## Cliente ideal (ICP)
- Lojas multimarcas de pijamas.
- Lojas de lingerie / moda intima / moda praia que tambem vendem pijamas.

## Excluir (nunca abordar)
- Lojas de pijamas com marca propria (ex.: loja que so vende a propria marca, fabricantes, redes de franquia).
- Atacadistas e fabricantes (sao concorrentes).
- Lojas sem CNPJ ativo (sem CNPJ encontrado, baixado, inapto ou suspenso). Regra do humano, 18/12/2026.

## Pipeline (um agente por etapa)
Fonte principal: base aberta de CNPJ da Receita Federal (gratuita, mensal). Google Maps/Places e busca na web sao apoio.
0. Atualizador da base (mensal): baixa a base de CNPJ da Receita, filtra as UFs das ondas ativas e grava no banco. CNPJ que foi baixado -> lead descartado.
1. Cacador: parte da base da Receita (CNPJs ativos com CNAE de varejo de vestuario 4781-4/00) e aplica o pre-filtro sem internet (config/icp.json): exclui CNAE secundario de atacado/confeccao; pontua palavras ligadas a pijama no nome, endereco comercial, e-mail com dominio proprio. Complemento: busca no Maps/web ("loja de pijamas" + cidade) para lojas com outro CNAE. Saida: lista bruta priorizada, sem duplicados.
2. Validador de CNPJ: situacao ativa + CNAE compativel (comercio varejista de roupas, lingerie, moda praia). Fonte: base da Receita + BrasilAPI.
3. Analista de redes: acha site e Instagram (nome, cidade, dominio do e-mail, telefone) e analisa bio e posts pela API oficial. Confere que o perfil e da UNIDADE local (endereco do CNPJ ou cidade na bio), nunca o perfil nacional da rede; posts que citam pijama sao conferidos automaticamente (ver .claude/agents/analista-redes.md). Vende pijama? Multimarca? Marca propria? Nota de fit 0-10. Na mesma busca, registra WhatsApp publicado.
4. Cacador de WhatsApp: celular com WhatsApp (telefone do CNPJ, link no Instagram, botao do site). "Confirmado" so com numero publicado pela loja; senao "provavel".
5. Redator: usa o MODELO UNICO de primeiro contato (config/mensagens/padrao.json, primeiro-contato-v1, aprovado pelo humano em 15/12/2026): texto fixo, sem variaveis, sem botoes, com "responda SAIR". O Redator nao escreve nem altera o texto; so monta o lote de rascunhos para aprovacao. Mudar o texto = nova versao aprovada pelo humano (e nova aprovacao da Meta).
6. Disparador/SDR: envia a mensagem unica e registra a resposta. SEM follow-up: quem nao responde nao recebe outra mensagem. Resposta positiva (quer conhecer/receber o catalogo) = encaminhar ao vendedor, que continua a conversa com a ficha da loja. Negativa = sem interesse, nao contatar de novo. SAIR = opt-out. Ambigua ou pergunta = revisao humana na sala do escritorio.
7. Maestro: fila de lotes por cidade/regiao, sem duplicados, metricas do funil. Regras em config/maestro.json (ver abaixo).
8. Analista de concorrentes (vigia diaria + semanal + mensal): estuda MARCAS, nao lojas. Diario: le so os posts novos das marcas em marcas_vigia (1 consulta Meta por marca), extrai os @ citados e le o perfil de cada @ novo; loja com cidade vira lead bruto com origem "concorrente:<marca>" (pipeline/concorrentes_vigia.py, tabelas marcas_vigia e citacoes_concorrentes). Marca que nunca rende cai para semanal. Semanal: paginas de revendedores e marcas novas na web. Mensal: Receita. (a) Descobre marcas de pijama que vendem no atacado: lista semente (config/concorrentes.json), base da Receita (CNAE de confeccao/atacado com palavra de pijama no nome) e busca na web. (b) Para cada marca: site, pagina "onde comprar"/revendedores, linktree e Instagram; classifica o modelo de venda (atacado para lojista, representantes, franquia, lojas proprias, so varejo). (c) Extrai lojas revendedoras, acha o CNPJ na base da Receita e manda para o funil com origem "concorrente:<marca>". (d) Lojas proprias e franquias de concorrentes = excluir. (e) Mantem o dicionario de marcas usado pelo Analista de redes (loja que divulga marca de pijama de terceiros = ja compra no atacado = sinal de fit). So informacao publica; a mensagem ao lojista nunca cita o concorrente.

## Agentes e scripts
Cada etapa tem um agente em .claude/agents/<nome>.md e um script em pipeline/ (0_atualizar_base, 1_cacador, 2_cnpj, localizador, 3_redes, 4_whatsapp, 5_redator, 6_disparador, 6_respostas, maestro, concorrentes_*).
Cacador do Maps (pipeline/cacador_maps.py): busca "<termo> em <cidade>" no Google Places com a sobra da cota do dia (ate 8 buscas/dia); loja nova entra 'bruto' com a ficha do Maps; CNPJ so ligado por telefone ou endereco.
Cliente de concorrente: o Analista de redes testa cada loja contra config/marcas_pijama.json (regra contra alarme falso para nomes comuns) e grava leads.cliente_concorrente; essas lojas vao primeiro nas filas. Revender marca de pijama de terceiros prova que a loja vende pijama e e multimarca: vende_pijama='sim', multimarca='sim' (regra automatica no 3_redes.py, decisao de 18/12/2026). A vigia dos posts das marcas passou a semanal.
Potencial (leads.potencial alto/medio/baixo): porte da Receita (faixa legal de faturamento declarada), tempo de empresa e capital social (pipeline/potencial.py). Nao ha faturamento publico.
Prioridade 0-100 (leads.prioridade_pontos): fit 50 (nota_fit; sem nota, estimativa do pre-filtro ate 25) + potencial 30 (porte da Receita, shopping/sala, seguidores, avaliacoes no Maps) + sinal de compra 20 (ja revende marca de pijama, citada por concorrente, vende pijama, pijama no nome, posts com pijama). Funcao atualizar_prioridades no banco; pesos em config/icp.json; todas as filas seguem essa ordem. Pontuacao unica (19/12/2026): para o humano, o escritorio, os relatorios e as planilhas mostram so a pontuacao 0-100 com a faixa A (70+, abordar primeiro), B (50-69, boa) ou C (abaixo de 50, so se sobrar espaco); limites em config/icp.json -> prioridade.faixas. A nota de fit 0-10 continua por dentro (decide a entrada no funil e vale ate 50 pontos) e aparece so no detalhe 'Por que essa pontuacao'. Os pontos do pre-filtro so ordenam o Cacador e nao aparecem na tela.
Limites e cotas (18/12/2026): no escritorio, Mais -> Limites e cotas (e atalho na mesa do Localizador, Analista de redes, Cacador de WhatsApp e Validador) mostra o uso de hoje/mes/ultima hora de Google Places, Meta, busca na web e Receita (funcao limites_uso, tabela consumo), o gasto acima da cota gratuita, as travas e a previsao das filas. Os tetos vem de config/maestro.json no build da pagina; todo agente que usa um recurso registra em consumo para a tela ficar certa.
Mapa de clientes e proximidade (18/12/2026, regra do humano): loja em prospeccao a ate 3 km (linha reta) de um cliente ativo (comprou nos ultimos 12 meses) vai para a revisao humana: status 'perto_de_cliente'; o humano Libera (volta a etapa anterior) ou Descarta, no escritorio (funcao decidir_proximidade). Agente proximidade (etapa 2a, pipeline/proximidade.py), logo depois do Validador. Coordenadas: Google Places so com localizacao (cota de geocodificacao separada, limites_por_etapa.geocodificacao), uma vez por loja e por cliente; o CEP gratuito so da o centro da cidade e nao serve. Clientes entram pelo relatorio do humano (pipeline/perfil_clientes.py --geo: CNPJ obrigatorio; endereco e ultima compra se houver; o que faltar vem da Receita). Raio e meses em config/maestro.json -> proximidade. O Disparador confere de novo antes de qualquer envio. No escritorio: Mais -> Mapa de clientes (funcao mapa_clientes).
Relatorios por periodo (19/12/2026): no escritorio, Mais -> Relatorios por periodo (este mes, mes passado, 7 ou 30 dias, ou datas escolhidas): funil do periodo com comparacao ao periodo anterior de mesmo tamanho, descartes por motivo, rendimento por fonte e por cidade, trabalho dos agentes, uso e custo, lojas qualificadas e planilha CSV. Funcao relatorio_periodo(empresa, inicio, fim) no banco (migration 021). Cada loja conta no periodo em que chegou a etapa pela primeira vez, pela tabela historico_status, que agora registra tambem a entrada do lead (trigger leads_historico_inicial); a entrada dos leads antigos foi reconstruida a partir de criado_em. Motivos e fontes sao agrupados por categoria_descarte e categoria_origem.
Termometro de qualidade (17/12/2026): funcao termometro(<config/maestro.json -> termometro>) no banco, com 5 medidores (acerto, fluxo, contato, custo, saude; depois do envio, resposta) em verde/amarelo/vermelho e nota 0-100. Aparece no escritorio (quadro "qualidade") e no resumo semanal do Maestro.
Pausado em 17/12/2026: vigia dos posts das marcas (0 lojas em 212 posts) e marketplace (so lojas online). O reconhecimento de marcas nos posts das lojas continua.
Lista para a Meta (18/12/2026): no escritorio, Mais -> Lista para a Meta gera o CSV de publico personalizado (colunas phone, phone, email, ct, st, zip, country) pela funcao lista_meta(qualificadas | ativas | exclusao, incluir_emails_pessoais). So lojas com CNPJ ativo, sem clientes Anna Kock e sem opt-out; a lista de exclusao junta clientes, pedidos e SAIR. Cada arquivo baixado ou copiado fica em execucoes (etapa lista_meta) pela funcao registrar_lista_meta. O arquivo nunca vai para o git. Minimo da Meta: 100 pessoas por publico.
Perfil da empresa (18/12/2026, base do produto para outras empresas): tudo que e especifico do produto (CNAEs alvo e concorrentes, palavras do nome, regex de produto em bio/posts, termos do Maps, palavras genericas) fica em config/empresas/<slug>/perfil.json, que aponta para icp, concorrentes, marcas, mensagens e regioes. Os scripts leem por pipeline/perfil.py (variavel EMPRESA, padrao anna-kock) e nao tem palavra de produto no codigo. Cada mudanca vira nova versao em perfis_icp (perfil.py --sql; funcoes registrar_perfil e perfil_ativo). Tabela empresas e coluna empresa_id (padrao 1 = Anna Kock) nas tabelas do funil. As colunas vende_pijama/posts_com_pijama significam "vende o produto da empresa".
Tela Perfil da empresa (escritorio, Mais -> Perfil da empresa): o humano edita atividades (CNAE) buscadas e de concorrentes, palavras-chave do nome (forte/medio/fraco), palavras que tiram pontos, redes a excluir, palavras do produto nas redes e no nome e termos do Maps. Grava em perfil_ajustes (funcao salvar_ajuste_perfil, historico em perfil_ajustes_hist); perfil_ativo() ja aplica os ajustes; os scripts recebem pela variavel PERFIL_AJUSTES (Maestro, passo 00). Editar na tela = decisao do humano (vale como aprovacao); vale a partir da proxima rodada.
Perfil dos clientes (pipeline/perfil_clientes.py): le a lista de clientes atuais (CSV com CNPJ), consulta a Receita pela BrasilAPI e diz atividade, porte, tempo, regioes e palavras do nome, quanto o perfil atual acharia desses clientes e propoe ajustes (so entram com aprovacao humana). Gera tambem a carga de clientes_anna_kock. Tabela de atividades em config/cnaes.json (Receita).
Clientes atuais da Anna Kock: tabela clientes_anna_kock; eh_cliente_anna_kock(lead) tira o lead do funil e o Redator nunca monta mensagem para quem ja compra.
Bio e site do Instagram ficam na evidencia instagram_bio: o Cacador de WhatsApp le dali, sem nova consulta a Meta.
Busca na web (18/12/2026): antes do Localizador, o Maestro pesquisa "nome + cidade + instagram" e "nome + cidade + pijama" (ate 35 buscas/dia util, sem cota do Google); @ so vale confirmado pela API oficial; tudo vira evidencia com a url. Rechecagem de descartadas por falta de pijama vai para revisao humana.
Ordem do lote: Cacador (Receita) -> Validador CNPJ -> Proximidade de clientes ativos -> Busca na web -> Localizador (Google Places: confirma loja aberta, site/Instagram e telefone; liga ao CNPJ por telefone ou endereco) -> Analista de redes (1 consulta a Meta com o @ confirmado; so adivinha o @ se o Maps nao trouxer) -> Cacador de WhatsApp -> Redator -> aprovacao humana -> Disparador.
Orcamento: hoje so cota gratuita (Google Places ate 900 buscas/mes, 40/dia util). Futuro, apos o projeto aprovado: Agente de orcamento, onde o usuario troca "gratis" por um valor personalizado e ve a projecao automatica de resultados (lojas encontradas, qualificadas, respostas e pedidos esperados para o gasto). Ate la nenhum gasto acima da cota gratuita.
Consumo: toda execucao registra o uso de cada recurso na tabela consumo (sql.Lote.execucao(..., consumo={...})); views consumo_mensal e resultados_por_lote; precos e cotas em precos_recursos. Base do futuro Agente de orcamento.
Os scripts nao tem senha do banco: geram .sql que o agente aplica no Supabase (projeto fuiiktaiqldpptojvquy). Toda chamada ao Instagram passa por pipeline/meta_api.py (orcamento e bloqueio automatico).
Decisao do usuario (16/12/2026): o envio pelo WhatsApp (numero exclusivo na Webge Conversas pela API oficial, verificacao da empresa, pagamento das conversas e modelo aprovado pela Meta) e a ULTIMA parte do projeto. Ate la, o funil para em pronto_para_envio com a mensagem aprovada.
O Disparador hoje so simula: nao tem codigo de envio e recusa enquanto faltar lote aprovado, numero exclusivo de prospeccao, modelo aprovado pela Meta, orcamento ou whatsapp.habilitado=true.

## Limites de busca (regra de todos os agentes)
- Valores em config/maestro.json (limites_por_etapa); nenhum agente roda acima deles nem procura atalho para contornar.
- Google Places (Localizador): ate 40 buscas/dia util, 900/mes, 40 por execucao. Cota gratuita: 1.000/mes. A trava diaria do Google Cloud esta em 75/dia (acima do nosso limite; nao alteravel na conta gratuita). Antes de rodar, o agente soma o consumo do dia e do mes na tabela consumo (recurso google_places) e passa em PLACES_USADAS_HOJE / PLACES_USADAS_MES; pipeline/places_api.py recusa ao bater o limite.
- Meta / Instagram (Analista de redes e de concorrentes): so por pipeline/meta_api.py; ate 60 consultas/hora, 40 por execucao, 20 s entre consultas; para com 50% do uso informado pela Meta; qualquer aviso da Meta bloqueia por 2 horas. So leitura publica (Business Discovery), sem login automatico nem raspagem.
- BrasilAPI / Receita: consultas espacadas (no minimo 1 s); a base da Receita e baixada uma vez por mes.
- Bateu o limite: o agente para, registra a execucao e o consumo, e o Maestro agenda a continuacao para o dia seguinte. Nada de gasto acima da cota gratuita sem aprovacao do humano (futuro Agente de orcamento).
- Rodadas (18 e 19/12/2026): SO DE SEGUNDA A SEXTA (fim de semana nada roda; a cota do fim de semana vai para os dias uteis). Completa as 8h47 (todas as etapas) e tres extras as 10h41, 12h41 e 16h41 so com Validador, Analista de redes (30 perfis por rodada), Cacador de WhatsApp e Redator. Google Maps e busca na web so na rodada completa (limite diario).
- Continuacao automatica: o Maestro retoma sozinho no dia seguinte, dentro desses limites, sem pedir intervencao. Envio de mensagem continua proibido sem aprovacao.

## Maestro: como decide
- Segue regras escritas em config/maestro.json; a IA so explica e sugere. Sugestoes de mudanca de criterio so valem com aprovacao humana.
- Fila: maior pontuacao do pre-filtro primeiro; limites diarios por etapa; dedup por CNPJ, telefone e Instagram; filiais = um contato; sem resposta = recontato so apos 6 meses; opt-out = nunca.
- Abre novo lote so se: lote atual quase todo processado, no maximo 1 lote aguardando aprovacao, e nenhuma resposta sem atendimento ha mais de 2 dias.
- Proxima cidade: nota por potencial, resultado de cidades parecidas, logistica e epoca do ano.
- Proxima regiao: o Maestro PROPOE quando as metas da onda sao atingidas; o humano APROVA. Se o volume foi atingido mas o resultado nao, propoe ajustes em vez de avancar.
- Freios (pausa e avisa, nunca retoma sozinho): opt-out alto no lote, qualidade do numero de WhatsApp rebaixada, gasto perto do teto, falhas seguidas numa etapa.

## Revisao humana (sala de aprovacao do escritorio 3D)
- Leads com proxima_acao iniciando em "A verificar" ou "Confirmar" esperam o humano. Ele decide no escritorio (painel/escritorio): Manter no funil, Conta-chave, Conferir no Maps ou Descartar. Cada decisao grava em leads e em evidencias (etapa revisao_humana).
- Todo agente que manda um lead para revisao preenche, no mesmo update: revisao_achado (o que encontrou, com as provas principais), revisao_sugestao (a sugestao e o porque), revisao_sugestao_acao (manter | chave | maps | descartar, ou null quando a decisao e do humano) e, se houver, revisao_dados (ex.: {"cnpj": "...", "nota_fit": 10}), aplicados se o humano escolher Manter. Sem isso o humano nao consegue decidir no escritorio.
- Agentes nunca decidem esses leads sozinhos e pulam leads com proxima_acao "Conta-chave" (abordagem direta do humano, fora do lote comum).
- Aprovacao de mensagens e lotes tambem e na sala: o Redator grava rascunhos (mensagens.status='rascunho'); o humano aprova cada mensagem (status 'aprovada') ou tira do lote (status 'cancelada', lead volta para com_whatsapp), e "Aprovar lote" grava lotes.aprovado_envio_em e aprovado_por. Aprovar nao envia: o Disparador so envia mensagem aprovada de lote aprovado e ainda continua bloqueado pelas outras travas.

## Ficha da loja
- Funcao ficha_loja(id) no banco junta tudo de uma loja (dados, contatos com origem, evidencias por etapa, citacoes de concorrentes, mensagens, opt-out); buscar_lojas(texto) busca por nome, cidade, CNPJ ou @. Telefones saem mascarados.
- No escritorio: clicar numa pasta abre a ficha; a barra de cima tem busca, Pendentes e Lojas (em andamento e arquivo). Da ficha de uma descartada o humano pode reabrir para revisao.
- Para a ficha ficar completa, todo agente registra o que achou em evidencias (etapa, campo, valor, fonte).

## Status de lead
bruto > validado > qualificado > com_whatsapp > pronto_para_envio > enviado > respondeu > pedido
Tambem: descartado (com motivo) e perto_de_cliente (a ate 3 km de cliente ativo, esperando a decisao humana).

## Regras de seguranca (obrigatorias)
- NUNCA enviar mensagem sem aprovacao humana do lote. Preparar lotes e parar.
- WhatsApp: usar API oficial (Meta Cloud API ou provedor), com opcao clara de sair. Sem disparo em massa.
- Instagram: poucos perfis por vez, sem automacao agressiva.
- LGPD: registrar a origem de cada dado e respeitar pedidos de remocao.
- Nao inventar dados: se nao confirmou, status "a verificar".
- Gastos (APIs pagas) e conexoes de contas: pedir confirmacao.

## Expansao por ondas
Piloto Florianopolis > Sul > Sudeste > Centro-Oeste > Nordeste e Norte. Mesmo time de agentes, regioes sao lotes de trabalho.
Configuracao por regiao: mensagem/catalogo (clima), frete e prazo, ritmo de envio.

## Metricas
Leads encontrados, validados, qualificados, com WhatsApp, enviados, taxa de resposta, primeiro pedido, ticket medio.
