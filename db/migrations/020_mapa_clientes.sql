-- Mapa de clientes ativos e regra de proximidade (18/12/2026)
-- Loja em prospeccao a ate X km (linha reta) de um cliente ativo vai para a revisao humana:
-- status 'perto_de_cliente'. So o humano libera (volta ao status anterior) ou descarta.
-- Cliente ativo = comprou nos ultimos N meses (padrao 12). Raio padrao 3 km (perfil da empresa).

alter table clientes_anna_kock
  add column if not exists endereco text,
  add column if not exists bairro text,
  add column if not exists cep text,
  add column if not exists uf text,
  add column if not exists lat double precision,
  add column if not exists lng double precision,
  add column if not exists geo_precisao text,   -- 'endereco' | 'rua' | 'cep' | 'cidade'
  add column if not exists geo_fonte text,
  add column if not exists geo_em timestamptz;

alter table leads
  add column if not exists lat double precision,
  add column if not exists lng double precision,
  add column if not exists geo_precisao text,
  add column if not exists geo_fonte text,
  add column if not exists proximidade jsonb,          -- cliente mais proximo, distancia, status anterior
  add column if not exists proximidade_decisao text check (proximidade_decisao in ('liberado','descartado')),
  add column if not exists proximidade_em timestamptz;

alter table leads drop constraint if exists leads_status_check;
alter table leads add constraint leads_status_check check (status = any (array[
  'bruto','validado','qualificado','com_whatsapp','pronto_para_envio','perto_de_cliente',
  'enviado','respondeu','pedido','descartado']));

-- distancia em linha reta (haversine), em km
create or replace function dist_km(a_lat double precision, a_lng double precision, b_lat double precision, b_lng double precision)
returns double precision language sql immutable as $$
  select 2 * 6371.0 * asin(sqrt(
    power(sin(radians(b_lat - a_lat) / 2), 2) +
    cos(radians(a_lat)) * cos(radians(b_lat)) * power(sin(radians(b_lng - a_lng) / 2), 2)))
$$;

create or replace function cliente_ativo(c clientes_anna_kock, p_meses int default 12)
returns boolean language sql stable as $$
  select coalesce(c.situacao, '') !~* 'inativ|baixad'
     and (c.ultima_compra is null or c.ultima_compra >= current_date - make_interval(months => p_meses))
$$;

-- cliente ativo mais proximo de um ponto
create or replace function cliente_mais_proximo(p_lat double precision, p_lng double precision,
  p_empresa bigint default 1, p_meses int default 12)
returns jsonb language sql stable as $$
  select jsonb_build_object('cliente_id', c.id, 'nome', c.nome, 'cidade', c.cidade, 'cnpj', c.cnpj,
           'ultima_compra', c.ultima_compra, 'precisao', c.geo_precisao,
           'distancia_km', round(dist_km(p_lat, p_lng, c.lat, c.lng)::numeric, 2))
  from clientes_anna_kock c
  where c.empresa_id = p_empresa and c.lat is not null and cliente_ativo(c, p_meses)
  order by dist_km(p_lat, p_lng, c.lat, c.lng)
  limit 1
$$;

-- Confere as lojas do funil que ja tem coordenada e ainda nao foram decididas.
-- Perto (<= raio): status 'perto_de_cliente', guarda o status anterior e o achado para a revisao.
create or replace function checar_proximidade(p_empresa bigint default 1, p_raio numeric default 3, p_meses int default 12)
returns jsonb language plpgsql as $$
declare r record; m jsonb; n int := 0; perto jsonb := '[]'::jsonb;
begin
  perform set_config('pipeline.etapa', 'proximidade', true);
  for r in select l.* from leads l
           where l.empresa_id = p_empresa and l.lat is not null and l.proximidade_decisao is null
             and l.status in ('bruto','validado','qualificado','com_whatsapp','pronto_para_envio')
  loop
    n := n + 1;
    m := cliente_mais_proximo(r.lat, r.lng, p_empresa, p_meses);
    if m is not null and (m->>'distancia_km')::numeric <= p_raio then
      update leads set
        proximidade = m || jsonb_build_object('status_antes', r.status, 'raio_km', p_raio,
                         'precisao_loja', r.geo_precisao, 'em', now()),
        status = 'perto_de_cliente',
        proxima_acao = 'A verificar: perto de cliente ativo',
        revisao_achado = format('A %s km (linha reta) do cliente ativo %s (%s).',
                           replace((m->>'distancia_km'), '.', ','), m->>'nome', coalesce(m->>'cidade', '-')),
        revisao_sugestao = 'Decidir: liberar para o funil ou descartar para proteger o cliente.'
      where id = r.id;
      perto := perto || jsonb_build_array(jsonb_build_object('lead_id', r.id, 'nome', r.nome) || m);
    end if;
  end loop;
  return jsonb_build_object('verificadas', n, 'perto', perto, 'raio_km', p_raio, 'meses', p_meses);
end $$;

-- Decisao humana (escritorio): 'liberado' volta ao status anterior; 'descartado' descarta com o motivo.
create or replace function decidir_proximidade(p_lead bigint, p_decisao text)
returns jsonb language plpgsql as $$
declare l leads; antes text;
begin
  if p_decisao not in ('liberado','descartado') then raise exception 'decisao invalida'; end if;
  select * into l from leads where id = p_lead and status = 'perto_de_cliente';
  if not found then return jsonb_build_object('ok', false, 'motivo', 'loja nao esta esperando essa decisao'); end if;
  perform set_config('pipeline.etapa', 'revisao_humana', true);
  antes := coalesce(l.proximidade->>'status_antes', 'validado');
  if p_decisao = 'liberado' then
    update leads set status = antes, proximidade_decisao = 'liberado', proximidade_em = now(),
      proxima_acao = 'Liberada por voce (perto de cliente ativo)', revisao_achado = null, revisao_sugestao = null
    where id = p_lead;
  else
    update leads set status = 'descartado', proximidade_decisao = 'descartado', proximidade_em = now(), proxima_acao = null,
      motivo_descarte = format('Perto de cliente ativo: %s a %s km (decisao humana)', l.proximidade->>'nome',
                               replace(l.proximidade->>'distancia_km', '.', ','))
    where id = p_lead;
  end if;
  insert into evidencias (lead_id, etapa, campo, valor, fonte)
  values (p_lead, 'revisao_humana', 'decisao_humana',
          format('proximidade: %s (cliente %s a %s km)', p_decisao, l.proximidade->>'nome', l.proximidade->>'distancia_km'),
          'Escritorio: revisao do usuario em ' || to_char(now() at time zone 'America/Sao_Paulo', 'DD/MM/YYYY'));
  return jsonb_build_object('ok', true, 'status', case when p_decisao = 'liberado' then antes else 'descartado' end);
end $$;

-- Dados do mapa para o escritorio
create or replace function mapa_clientes(p_empresa bigint default 1, p_raio numeric default 3, p_meses int default 12)
returns jsonb language sql stable as $$
  select jsonb_build_object(
    'raio_km', p_raio, 'meses', p_meses, 'em', now(),
    'clientes', coalesce((select jsonb_agg(jsonb_build_object('id', c.id, 'nome', c.nome, 'cidade', c.cidade, 'uf', c.uf,
        'lat', round(c.lat::numeric, 5), 'lng', round(c.lng::numeric, 5), 'precisao', c.geo_precisao,
        'ultima_compra', c.ultima_compra, 'ativo', cliente_ativo(c, p_meses)) order by c.nome)
      from clientes_anna_kock c where c.empresa_id = p_empresa), '[]'::jsonb),
    'sem_coordenada', (select count(*) from clientes_anna_kock c where c.empresa_id = p_empresa and c.lat is null),
    'lojas', coalesce((select jsonb_agg(jsonb_build_object('id', l.id, 'nome', l.nome, 'cidade', l.cidade, 'status', l.status,
        'lat', round(l.lat::numeric, 5), 'lng', round(l.lng::numeric, 5), 'precisao', l.geo_precisao,
        'perto', l.proximidade, 'decisao', l.proximidade_decisao))
      from leads l where l.empresa_id = p_empresa and l.lat is not null and l.status <> 'descartado'), '[]'::jsonb),
    'pendentes', (select count(*) from leads l where l.empresa_id = p_empresa and l.status = 'perto_de_cliente'));
$$;

grant execute on function dist_km(double precision,double precision,double precision,double precision),
  cliente_ativo(clientes_anna_kock,int), cliente_mais_proximo(double precision,double precision,bigint,int),
  checar_proximidade(bigint,numeric,int), decidir_proximidade(bigint,text), mapa_clientes(bigint,numeric,int)
  to authenticated, service_role;
