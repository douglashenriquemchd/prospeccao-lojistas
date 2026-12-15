-- Ficha da loja: junta numa consulta tudo o que cada agente coletou (escritorio 3D e agentes).
-- Telefones saem mascarados (so os 4 ultimos digitos); site e Instagram saem inteiros.
create or replace function public.ficha_loja(p_id bigint)
returns jsonb language sql stable security invoker set search_path = public as $$
  select jsonb_build_object(
    'loja', to_jsonb(l) - 'nome_normalizado' - 'cidade_normalizada',
    'lote', (select jsonb_build_object('id', lt.id, 'descricao', lt.descricao, 'aprovado_envio_em', lt.aprovado_envio_em) from lotes lt where lt.id = l.lote_id),
    'canais', coalesce((select jsonb_agg(jsonb_build_object(
        'tipo', c.tipo,
        'valor', case when c.tipo in ('whatsapp','telefone','celular','fixo') then '••• ' || right(regexp_replace(c.valor,'\D','','g'),4) else c.valor end,
        'detalhe', c.detalhe, 'origem', c.origem, 'verificado', c.verificado, 'em', c.coletado_em) order by c.id)
      from canais c where c.lead_id = l.id), '[]'),
    'evidencias', coalesce((select jsonb_agg(jsonb_build_object('etapa', e.etapa, 'campo', e.campo, 'valor', case when e.campo = 'cnpj' then left(e.valor, 600) else regexp_replace(left(e.valor, 600), '\+?\d{4,}(\d{4})', '•••\1', 'g') end, 'fonte', e.fonte, 'em', e.registrado_em) order by e.id)
      from evidencias e where e.lead_id = l.id), '[]'),
    'citacoes', coalesce((select jsonb_agg(jsonb_build_object('marca', ci.marca_instagram, 'trecho', left(ci.trecho,300), 'link', ci.link, 'em', ci.post_em) order by ci.id)
      from citacoes_concorrentes ci where ci.lead_id = l.id), '[]'),
    'mensagens', coalesce((select jsonb_agg(jsonb_build_object('id', m.id, 'sequencia', m.sequencia, 'texto', m.texto, 'status', m.status,
        'criada', m.criado_em, 'aprovada', m.aprovada_em, 'enviada', m.enviada_em, 'resposta', m.resposta, 'respondida', m.respondida_em) order by m.sequencia)
      from mensagens m where m.lead_id = l.id), '[]'),
    'opt_out', exists (select 1 from opt_out o join canais c on c.lead_id = l.id
      where regexp_replace(o.valor,'\D','','g') <> '' and regexp_replace(o.valor,'\D','','g') = regexp_replace(c.valor,'\D','','g'))
  )
  from leads l where l.id = p_id;
$$;

-- Busca por nome, CNPJ, cidade ou @ (para a caixa de busca do escritorio)
create or replace function public.buscar_lojas(p_q text, p_lim int default 20)
returns jsonb language sql stable security invoker set search_path = public as $$
  select coalesce(jsonb_agg(r), '[]') from (
    select l.id, l.nome, l.cidade, l.status, l.nota_fit nota, left(l.proxima_acao, 80) acao
    from leads l
    where length(trim(p_q)) >= 2 and (
      l.nome ilike '%' || p_q || '%' or l.cidade ilike '%' || p_q || '%'
      or (regexp_replace(p_q,'\D','','g') <> '' and length(regexp_replace(p_q,'\D','','g')) >= 4 and l.cnpj like '%' || regexp_replace(p_q,'\D','','g') || '%')
      or exists (select 1 from canais c where c.lead_id = l.id and c.tipo in ('instagram','site') and c.valor ilike '%' || ltrim(p_q,'@') || '%'))
    order by (l.status = 'descartado'), l.nome limit greatest(1, least(p_lim, 50))) r;
$$;

revoke all on function public.ficha_loja(bigint) from public, anon;
revoke all on function public.buscar_lojas(text, int) from public, anon;

-- 008b (aplicada no banco): telefones dentro das evidencias aparecem so com os 4 ultimos digitos.
