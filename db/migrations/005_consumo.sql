-- 005: consumo por execucao e resultados por lote (base do futuro Agente de orcamento).
-- Cada execucao registra quanto usou de cada recurso. O custo e estimado pela tabela
-- precos_recursos, que guarda a cota gratuita e o preco vigente de cada recurso.

create table precos_recursos (
  recurso              text primary key,
  unidade              text not null,
  cota_gratuita_mes    integer not null default 0,
  preco_por_mil        numeric(10,2) not null default 0,
  moeda                text not null default 'USD',
  fonte                text not null,
  vigente_desde        date not null default current_date
);

insert into precos_recursos (recurso, unidade, cota_gratuita_mes, preco_por_mil, moeda, fonte) values
 ('meta_graph',      'consulta Business Discovery', 0,    0,     'USD', 'API gratuita; limite por hora do app (config/maestro.json)'),
 ('brasilapi',       'consulta de CNPJ',            0,    0,     'BRL', 'API publica gratuita'),
 ('receita_dados',   'download mensal da base',     0,    0,     'BRL', 'Dados abertos da Receita Federal'),
 ('google_places',   'Text Search Enterprise',      1000, 35.00, 'USD', 'developers.google.com/maps/billing-and-pricing/pricing, consultado em 15/12/2026'),
 ('whatsapp_cloud',  'mensagem de marketing',       0,    0,     'USD', 'A definir: conferir a tabela da Meta para o Brasil antes do envio piloto');

create table consumo (
  id            bigint generated always as identity primary key,
  execucao_id   bigint references execucoes(id) on delete cascade,
  etapa         text not null,
  lote_id       text references lotes(id),
  recurso       text not null references precos_recursos(recurso),
  unidades      integer not null check (unidades >= 0),
  origem        text not null default 'medido' check (origem in ('medido', 'estimado')),
  registrado_em timestamptz not null default now()
);
create index consumo_execucao_idx on consumo (execucao_id);
create index consumo_lote_idx on consumo (lote_id);
create index consumo_recurso_mes_idx on consumo (recurso, registrado_em);

alter table precos_recursos enable row level security;
alter table consumo enable row level security;

-- Consumo por mes e recurso, com o que ficou dentro da cota gratuita e o custo estimado.
create view consumo_mensal with (security_invoker = true) as
select date_trunc('month', c.registrado_em at time zone 'America/Sao_Paulo')::date as mes,
       c.recurso,
       sum(c.unidades)::int as unidades,
       p.cota_gratuita_mes,
       case when p.preco_por_mil = 0 then 0 else greatest(sum(c.unidades) - p.cota_gratuita_mes, 0) end::int as acima_da_cota,
       round(greatest(sum(c.unidades) - p.cota_gratuita_mes, 0) * p.preco_por_mil / 1000.0, 2) as custo_estimado,
       p.moeda
from consumo c join precos_recursos p using (recurso)
group by 1, 2, p.cota_gratuita_mes, p.preco_por_mil, p.moeda;

-- Resultados e consumo por lote: o que cada lote rendeu e quanto usou.
create view resultados_por_lote with (security_invoker = true) as
select l.id as lote_id,
       l.regiao,
       count(d.id)                                                         as leads,
       count(d.id) filter (where d.status <> 'descartado')                 as ativos,
       count(d.id) filter (where d.status = 'descartado')                  as descartados,
       count(d.id) filter (where exists (select 1 from canais c where c.lead_id = d.id and c.tipo = 'instagram')) as com_instagram,
       count(d.id) filter (where d.status in ('qualificado','com_whatsapp','pronto_para_envio','enviado','respondeu','pedido')) as qualificados,
       count(d.id) filter (where exists (select 1 from canais c where c.lead_id = d.id and c.tipo = 'whatsapp')) as com_whatsapp,
       count(d.id) filter (where d.status in ('enviado','respondeu','pedido'))  as enviados,
       count(d.id) filter (where d.status in ('respondeu','pedido'))            as responderam,
       count(d.id) filter (where d.status = 'pedido')                           as pedidos,
       coalesce((select sum(unidades) from consumo k where k.lote_id = l.id and k.recurso = 'meta_graph'), 0)     as consultas_meta,
       coalesce((select sum(unidades) from consumo k where k.lote_id = l.id and k.recurso = 'brasilapi'), 0)      as consultas_cnpj,
       coalesce((select sum(unidades) from consumo k where k.lote_id = l.id and k.recurso = 'google_places'), 0)  as buscas_places,
       coalesce((select sum(unidades) from consumo k where k.lote_id = l.id and k.recurso = 'whatsapp_cloud'), 0) as mensagens_whatsapp
from lotes l left join leads d on d.lote_id = l.id
group by l.id, l.regiao;
