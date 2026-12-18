-- Generalizacao (18/12/2026): o sistema passa a ter empresas e perfil do cliente ideal versionado.
-- A Anna Kock e a empresa 1. Todas as tabelas ganham empresa_id (padrao 1), entao nada do piloto muda.
-- O isolamento por usuario (login + RLS) entra com o sistema web.

create table if not exists empresas (
  id         bigint primary key,
  slug       text not null unique,
  nome       text not null,
  criado_em  timestamptz not null default now()
);
insert into empresas (id, slug, nome) values (1, 'anna-kock', 'Anna Kock Sleepwear') on conflict (id) do nothing;

create table if not exists perfis_icp (
  id          bigserial primary key,
  empresa_id  bigint not null references empresas(id),
  versao      int not null,
  hash        text not null,
  documento   jsonb not null,           -- perfil.json + icp + concorrentes + marcas de terceiros + mensagens
  origem      text not null,            -- arquivo, assistente manual, lista de clientes
  ativo       boolean not null default true,
  criado_em   timestamptz not null default now(),
  unique (empresa_id, versao)
);
create index if not exists perfis_icp_ativo on perfis_icp (empresa_id) where ativo;

-- Grava uma nova versao so quando o documento mudou (mesmo hash = devolve a versao atual).
create or replace function registrar_perfil(p_empresa bigint, p_slug text, p_nome text, p_doc jsonb, p_hash text, p_origem text)
returns int language plpgsql as $$
declare v int; h text;
begin
  insert into empresas (id, slug, nome) values (p_empresa, p_slug, p_nome)
    on conflict (id) do update set nome = excluded.nome;
  select versao, hash into v, h from perfis_icp where empresa_id = p_empresa and ativo order by versao desc limit 1;
  if h = p_hash then return v; end if;
  update perfis_icp set ativo = false where empresa_id = p_empresa and ativo;
  insert into perfis_icp (empresa_id, versao, hash, documento, origem)
    values (p_empresa, coalesce(v, 0) + 1, p_hash, p_doc, p_origem);
  return coalesce(v, 0) + 1;
end $$;

create or replace function perfil_ativo(p_empresa bigint default 1) returns jsonb
language sql stable as $$
  select documento from perfis_icp where empresa_id = p_empresa and ativo order by versao desc limit 1
$$;

-- empresa_id em todas as tabelas de trabalho (padrao 1 = Anna Kock)
do $$
declare t text;
begin
  foreach t in array array['leads','canais','evidencias','mensagens','lotes','execucoes','consumo','opt_out',
                           'clientes_anna_kock','historico_status','estado_agentes','citacoes_concorrentes','marcas_vigia']
  loop
    execute format('alter table %I add column if not exists empresa_id bigint not null default 1 references empresas(id)', t);
  end loop;
end $$;
create index if not exists leads_empresa on leads (empresa_id);
