-- Relatorios por periodo (19/12/2026, pedido do humano).
-- 1) historico_status passa a registrar tambem a entrada do lead (antes so as mudancas);
-- 2) reconstroi a entrada dos leads antigos a partir de criado_em;
-- 3) relatorio_periodo(empresa, inicio, fim): funil, comparacao com o periodo anterior,
--    descartes por motivo, rendimento por fonte e cidade, trabalho dos agentes, consumo e custo.
-- Datas inclusivas, no horario de Brasilia.

create or replace function registrar_status_inicial()
returns trigger language plpgsql set search_path = '' as $$
begin
  insert into public.historico_status (lead_id, de_status, para_status, etapa, motivo, registrado_em, empresa_id)
  values (new.id, null, new.status,
          coalesce(nullif(current_setting('pipeline.etapa', true), ''), 'coleta'),
          case when new.status = 'descartado' then new.motivo_descarte end,
          coalesce(new.criado_em, now()), coalesce(new.empresa_id, 1));
  return new;
end $$;

drop trigger if exists leads_historico_inicial on leads;
create trigger leads_historico_inicial after insert on leads
  for each row execute function registrar_status_inicial();

-- entrada reconstruida para quem ainda nao tem (status de entrada = de_status da 1a mudanca, ou o status atual)
insert into historico_status (lead_id, de_status, para_status, etapa, motivo, registrado_em, empresa_id)
select l.id, null, coalesce(f.de_status, l.status), 'reconstruido',
       'entrada reconstruida a partir de criado_em (19/12/2026)', l.criado_em, l.empresa_id
from leads l
left join lateral (select h.de_status from historico_status h where h.lead_id = l.id
                   order by h.registrado_em, h.id limit 1) f on true
where not exists (select 1 from historico_status h where h.lead_id = l.id and h.de_status is null);

create or replace function rank_status(s text)
returns int language sql immutable set search_path = '' as $$
  select case s when 'bruto' then 1 when 'validado' then 2 when 'qualificado' then 3
    when 'com_whatsapp' then 4 when 'pronto_para_envio' then 5 when 'enviado' then 6
    when 'respondeu' then 7 when 'pedido' then 8 end
$$;

create or replace function categoria_descarte(m text)
returns text language sql immutable set search_path = '' as $$
  select case
    when m is null or btrim(m) = '' then 'Sem motivo registrado'
    when m ilike 'Descartada por voce%' or m ilike '%revisao humana%' then 'Decisão sua na revisão'
    when m ilike '%cliente ativo%' or m ilike '%perto de cliente%' then 'Perto de cliente ativo'
    when m ilike '%sem cnpj%' or (m ilike '%cnpj%' and (m ilike '%baixad%' or m ilike '%inapt%' or m ilike '%suspens%' or m ilike '%nao encontrad%')) then 'Sem CNPJ ativo'
    when m ilike '%concorrente%' or m ilike '%atacad%' or m ilike '%fabric%' or m ilike '%confec%'
      or m ilike '%marca propria%' or m ilike '%franquia%' then 'Concorrente ou marca própria'
    when m ilike '%sem sinal%' or m ilike '%sem pijama%' or m ilike '%sem o produto%' then 'Não vende o produto'
    when m ilike 'nota %abaixo do corte%' then 'Nota baixa nas redes'
    when m ilike '%parad%' or m ilike '%fechad%' then 'Loja parada ou fechada'
    when m ilike '%fora do perfil%' then 'Fora do perfil'
    else 'Outros' end
$$;

create or replace function categoria_origem(o text)
returns text language sql immutable set search_path = '' as $$
  select case
    when o ilike 'concorrente%' then 'Clientes de concorrentes'
    when o ilike '%maps%' then 'Google Maps'
    when o ilike 'receita%' then 'Receita Federal'
    when o ilike 'CSV%' then 'Planilha inicial'
    when o ilike '%web%' then 'Busca na web'
    else 'Outras' end
$$;

-- numeros do funil num intervalo [t0, t1): cada loja conta na etapa quando chega nela pela primeira vez
create or replace function relatorio_numeros(p_empresa bigint, t0 timestamptz, t1 timestamptz)
returns jsonb language sql stable set search_path = '' as $$
  with ch as (
    select h.lead_id,
      min(h.registrado_em) filter (where public.rank_status(h.para_status) >= 2) f2,
      min(h.registrado_em) filter (where public.rank_status(h.para_status) >= 3) f3,
      min(h.registrado_em) filter (where public.rank_status(h.para_status) >= 4) f4,
      min(h.registrado_em) filter (where public.rank_status(h.para_status) >= 5) f5,
      min(h.registrado_em) filter (where public.rank_status(h.para_status) >= 8) f8
    from public.historico_status h
    join public.leads l on l.id = h.lead_id and l.empresa_id = p_empresa
    group by h.lead_id)
  select jsonb_build_object(
    'encontradas', (select count(*) from public.leads l where l.empresa_id = p_empresa and l.criado_em >= t0 and l.criado_em < t1),
    'validadas', (select count(*) from ch where f2 >= t0 and f2 < t1),
    'analisadas', (select count(distinct e.lead_id) from public.evidencias e join public.leads l on l.id = e.lead_id and l.empresa_id = p_empresa
                   where e.etapa = 'analista_redes' and e.registrado_em >= t0 and e.registrado_em < t1),
    'qualificadas', (select count(*) from ch where f3 >= t0 and f3 < t1),
    'com_whatsapp', (select count(*) from ch where f4 >= t0 and f4 < t1),
    'prontas', (select count(*) from ch where f5 >= t0 and f5 < t1),
    'aprovadas', (select count(*) from public.mensagens m where m.empresa_id = p_empresa and m.aprovada_em >= t0 and m.aprovada_em < t1),
    'enviadas', (select count(*) from public.mensagens m where m.empresa_id = p_empresa and m.enviada_em >= t0 and m.enviada_em < t1),
    'respostas', (select count(*) from public.mensagens m where m.empresa_id = p_empresa and m.respondida_em >= t0 and m.respondida_em < t1),
    'pedidos', (select count(*) from ch where f8 >= t0 and f8 < t1),
    'opt_out', (select count(*) from public.opt_out o where o.empresa_id = p_empresa and o.registrado_em >= t0 and o.registrado_em < t1),
    'descartadas', (select count(distinct h.lead_id) from public.historico_status h join public.leads l on l.id = h.lead_id and l.empresa_id = p_empresa
                    where h.para_status = 'descartado' and h.registrado_em >= t0 and h.registrado_em < t1),
    'decisoes_suas', (select count(distinct e.lead_id) from public.evidencias e join public.leads l on l.id = e.lead_id and l.empresa_id = p_empresa
                      where e.etapa = 'revisao_humana' and e.registrado_em >= t0 and e.registrado_em < t1))
$$;

create or replace function relatorio_periodo(p_empresa bigint, p_ini date, p_fim date)
returns jsonb language plpgsql stable set search_path = '' as $$
declare
  tz constant text := 'America/Sao_Paulo';
  v_fim date := least(greatest(p_fim, p_ini), p_ini + 400);
  dias int := v_fim - p_ini + 1;
  t0 timestamptz := p_ini::timestamp at time zone tz;
  t1 timestamptz := (v_fim + 1)::timestamp at time zone tz;
  a0 timestamptz := (p_ini - dias)::timestamp at time zone tz;
  r jsonb;
begin
  with ch as (
    select h.lead_id,
      min(h.registrado_em) filter (where public.rank_status(h.para_status) >= 3) f3
    from public.historico_status h join public.leads l on l.id = h.lead_id and l.empresa_id = p_empresa
    group by h.lead_id),
  desc_p as (
    select distinct on (h.lead_id) h.lead_id, coalesce(h.motivo, l.motivo_descarte) motivo
    from public.historico_status h join public.leads l on l.id = h.lead_id and l.empresa_id = p_empresa
    where h.para_status = 'descartado' and h.registrado_em >= t0 and h.registrado_em < t1
    order by h.lead_id, h.registrado_em desc),
  novos as (
    select l.*, ch.f3 from public.leads l left join ch on ch.lead_id = l.id
    where l.empresa_id = p_empresa and l.criado_em >= t0 and l.criado_em < t1),
  cons as (
    select c.id, c.recurso, c.registrado_em, c.unidades,
      sum(c.unidades) over (partition by c.recurso, date_trunc('month', c.registrado_em at time zone tz)
                            order by c.registrado_em, c.id) cum
    from public.consumo c
    where c.empresa_id = p_empresa and c.registrado_em < t1
      and c.registrado_em >= (date_trunc('month', t0 at time zone tz) at time zone tz))
  select jsonb_build_object(
    'periodo', jsonb_build_object('ini', p_ini, 'fim', v_fim, 'dias', dias,
                                  'ant_ini', p_ini - dias, 'ant_fim', p_ini - 1),
    'atual', public.relatorio_numeros(p_empresa, t0, t1),
    'anterior', public.relatorio_numeros(p_empresa, a0, t0),
    'descartes', coalesce((select jsonb_agg(jsonb_build_object('motivo', m, 'n', n) order by n desc, m)
       from (select public.categoria_descarte(motivo) m, count(*) n from desc_p group by 1) x), '[]'),
    'origens', coalesce((select jsonb_agg(jsonb_build_object('origem', o, 'encontradas', n, 'qualificadas', q, 'descartadas', d) order by n desc, o)
       from (select public.categoria_origem(origem_registro) o, count(*) n,
                    count(*) filter (where f3 is not null) q, count(*) filter (where status = 'descartado') d
             from novos group by 1) x), '[]'),
    'cidades', coalesce((select jsonb_agg(jsonb_build_object('cidade', cidade, 'uf', uf, 'encontradas', n, 'qualificadas', q) order by q desc, n desc, cidade)
       from (select coalesce(l.cidade, '?') cidade, coalesce(l.uf, '') uf,
                    count(*) filter (where l.criado_em >= t0 and l.criado_em < t1) n,
                    count(*) filter (where ch.f3 >= t0 and ch.f3 < t1) q
             from public.leads l left join ch on ch.lead_id = l.id
             where l.empresa_id = p_empresa and ((l.criado_em >= t0 and l.criado_em < t1) or (ch.f3 >= t0 and ch.f3 < t1))
             group by 1, 2) x), '[]'),
    'agentes', coalesce((select jsonb_agg(jsonb_build_object('etapa', etapa, 'lojas', n, 'achados', a) order by n desc)
       from (select e.etapa, count(distinct e.lead_id) n, count(*) a
             from public.evidencias e join public.leads l on l.id = e.lead_id and l.empresa_id = p_empresa
             where e.registrado_em >= t0 and e.registrado_em < t1 group by 1) x), '[]'),
    'rodadas', (select count(*) from public.execucoes x where x.empresa_id = p_empresa and x.etapa in ('maestro', 'maestro_extra')
                and x.executado_em >= t0 and x.executado_em < t1),
    'consumo', coalesce((select jsonb_agg(jsonb_build_object('recurso', recurso, 'unidade', unidade, 'unidades', un,
                         'acima_cota', acima, 'custo', round(acima * preco / 1000.0, 2), 'moeda', moeda) order by un desc)
       from (select c.recurso, p.unidade, p.preco_por_mil preco, p.moeda,
                    sum(c.unidades) filter (where c.registrado_em >= t0) un,
                    coalesce(sum(greatest(0, c.cum - p.cota_gratuita_mes) - greatest(0, c.cum - c.unidades - p.cota_gratuita_mes))
                             filter (where c.registrado_em >= t0 and p.cota_gratuita_mes > 0), 0) acima
             from cons c join public.precos_recursos p on p.recurso = c.recurso
             group by 1, 2, 3, 4) x where un > 0), '[]'),
    'serie', (select jsonb_agg(jsonb_build_object('dia', d,
        'encontradas', (select count(*) from public.leads l where l.empresa_id = p_empresa
                        and l.criado_em >= d::timestamp at time zone tz and l.criado_em < (d + 1)::timestamp at time zone tz),
        'qualificadas', (select count(*) from ch where ch.f3 >= d::timestamp at time zone tz and ch.f3 < (d + 1)::timestamp at time zone tz),
        'descartadas', (select count(distinct h.lead_id) from public.historico_status h join public.leads l on l.id = h.lead_id and l.empresa_id = p_empresa
                        where h.para_status = 'descartado' and h.registrado_em >= d::timestamp at time zone tz
                          and h.registrado_em < (d + 1)::timestamp at time zone tz)) order by d)
       from generate_series(p_ini, v_fim, interval '1 day') g(dd), lateral (select dd::date d) z),
    'lojas', coalesce((select jsonb_agg(jsonb_build_object('id', l.id, 'nome', l.nome, 'cidade', l.cidade, 'uf', l.uf,
                        'status', l.status, 'nota_fit', l.nota_fit, 'prioridade', l.prioridade_pontos,
                        'origem', public.categoria_origem(l.origem_registro), 'qualificada_em', ch.f3) order by ch.f3)
       from ch join public.leads l on l.id = ch.lead_id where ch.f3 >= t0 and ch.f3 < t1), '[]'),
    'gerado_em', now())
  into r;
  return r;
end $$;

grant execute on function rank_status(text), categoria_descarte(text), categoria_origem(text),
  relatorio_numeros(bigint, timestamptz, timestamptz), relatorio_periodo(bigint, date, date)
  to authenticated, service_role;
