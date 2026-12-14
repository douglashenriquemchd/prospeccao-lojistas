-- Banco de leads (Postgres / Supabase) - prospeccao de lojistas annakocksleepwear
-- Regras: nada entra sem origem; dado nao confirmado = 'a verificar'.
-- RLS ligado em todas as tabelas e SEM politicas: a chave publica (anon) nao le nada.
-- Acesso so pelo painel do Supabase e pelos agentes com chave de servico.

create table lotes (
    id          text primary key,
    descricao   text not null,
    regiao      text,
    onda        text,
    aprovado_envio_em  timestamptz,       -- aprovacao humana do lote (etapas 5/6)
    aprovado_por       text,
    criado_em   timestamptz not null default now()
);

create table leads (
    id                  bigint generated always as identity primary key,
    nome                text not null,
    nome_normalizado    text not null,
    cidade              text not null,
    cidade_normalizada  text not null,
    uf                  text,
    bairro              text,
    lote_id             text references lotes(id),
    tipo_declarado      text,
    status              text not null default 'bruto' check (status in (
                          'bruto','validado','qualificado','com_whatsapp',
                          'pronto_para_envio','enviado','respondeu','pedido','descartado')),
    motivo_descarte     text,
    prioridade          boolean not null default false,
    suspeita_descarte   text,
    observacao          text,
    proxima_acao        text,
    cnpj                text,
    cnpj_status         text not null default 'a verificar',
    cnpj_situacao       text,
    cnae_principal      text,
    cnae_compativel     boolean,
    vende_pijama        text not null default 'a verificar',
    multimarca          text not null default 'a verificar',
    marca_propria       text not null default 'a verificar',
    nota_fit            smallint check (nota_fit between 0 and 10),
    whatsapp_status     text not null default 'a verificar',
    origem_registro     text not null,
    criado_em           timestamptz not null default now(),
    atualizado_em       timestamptz not null default now(),
    unique (nome_normalizado, cidade_normalizada),
    constraint descarte_tem_motivo check (status <> 'descartado' or motivo_descarte is not null)
);
create unique index leads_cnpj_unico on leads (cnpj) where cnpj is not null;
create index leads_status_idx on leads (status);
create index leads_lote_idx on leads (lote_id);

create table canais (
    id             bigint generated always as identity primary key,
    lead_id        bigint not null references leads(id) on delete cascade,
    tipo           text not null check (tipo in ('telefone','whatsapp','site','instagram','facebook','email')),
    valor          text not null,
    valor_original text,
    detalhe        text,
    origem         text not null,
    verificado     text not null default 'a verificar',
    coletado_em    timestamptz not null default now(),
    unique (lead_id, tipo, valor)
);
create index canais_valor_idx on canais (tipo, valor);

create table evidencias (
    id            bigint generated always as identity primary key,
    lead_id       bigint not null references leads(id) on delete cascade,
    etapa         text not null,
    campo         text not null,
    valor         text,
    fonte         text not null,
    registrado_em timestamptz not null default now()
);
create index evidencias_lead_idx on evidencias (lead_id);

create table historico_status (
    id            bigint generated always as identity primary key,
    lead_id       bigint not null references leads(id) on delete cascade,
    de_status     text,
    para_status   text not null,
    etapa         text not null,
    motivo        text,
    registrado_em timestamptz not null default now()
);
create index historico_lead_idx on historico_status (lead_id);

create table opt_out (
    id            bigint generated always as identity primary key,
    tipo          text not null check (tipo in ('telefone','cnpj','nome_cidade','instagram','email')),
    valor         text not null,
    motivo        text,
    registrado_em timestamptz not null default now(),
    unique (tipo, valor)
);

create table execucoes (
    id            bigint generated always as identity primary key,
    etapa         text not null,
    lote_id       text,
    resumo        jsonb,
    executado_em  timestamptz not null default now()
);

-- atualizado_em automatico
create or replace function tocar_atualizado_em() returns trigger
language plpgsql set search_path = '' as $$
begin new.atualizado_em := now(); return new; end $$;
create trigger leads_atualizado_em before update on leads
    for each row execute function tocar_atualizado_em();

-- historico automatico de status
create or replace function registrar_mudanca_status() returns trigger
language plpgsql set search_path = '' as $$
begin
  if new.status is distinct from old.status then
    insert into public.historico_status (lead_id, de_status, para_status, etapa, motivo)
    values (new.id, old.status, new.status,
            coalesce(current_setting('pipeline.etapa', true), 'manual'),
            case when new.status = 'descartado' then new.motivo_descarte end);
  end if;
  return new;
end $$;
create trigger leads_historico_status after update of status on leads
    for each row execute function registrar_mudanca_status();

-- Funil por lote (respeita RLS de quem consulta)
create view funil_por_lote with (security_invoker = true) as
select lote_id,
       count(*) filter (where status = 'bruto')              as bruto,
       count(*) filter (where status = 'validado')           as validado,
       count(*) filter (where status = 'qualificado')        as qualificado,
       count(*) filter (where status = 'com_whatsapp')       as com_whatsapp,
       count(*) filter (where status = 'pronto_para_envio')  as pronto_para_envio,
       count(*) filter (where status = 'enviado')            as enviado,
       count(*) filter (where status = 'respondeu')          as respondeu,
       count(*) filter (where status = 'pedido')             as pedido,
       count(*) filter (where status = 'descartado')         as descartado,
       count(*)                                              as total
from leads group by lote_id;

alter table lotes            enable row level security;
alter table leads            enable row level security;
alter table canais           enable row level security;
alter table evidencias       enable row level security;
alter table historico_status enable row level security;
alter table opt_out          enable row level security;
alter table execucoes        enable row level security;
