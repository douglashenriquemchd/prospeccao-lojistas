-- Revisao humana na sala de aprovacao do escritorio 3D.
-- Todo agente que marca um lead "A verificar" preenche o que encontrou e a sugestao dele,
-- para o humano decidir com as mesmas informacoes que veria no chat.
alter table leads
  add column if not exists revisao_achado text,
  add column if not exists revisao_sugestao text,
  add column if not exists revisao_sugestao_acao text,
  add column if not exists revisao_dados jsonb;

alter table leads drop constraint if exists leads_revisao_sugestao_acao_check;
alter table leads add constraint leads_revisao_sugestao_acao_check
  check (revisao_sugestao_acao is null or revisao_sugestao_acao in ('manter','chave','maps','descartar'));

comment on column leads.revisao_achado is 'O que o agente encontrou (texto curto, com as provas principais)';
comment on column leads.revisao_sugestao is 'Sugestao do agente ao humano, com o porque';
comment on column leads.revisao_sugestao_acao is 'Botao sugerido: manter, chave, maps ou descartar';
comment on column leads.revisao_dados is 'Dados aplicados se o humano escolher Manter (ex.: {"cnpj": "...", "nota_fit": 10})';
