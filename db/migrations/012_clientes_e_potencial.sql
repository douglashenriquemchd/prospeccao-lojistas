-- Clientes atuais da Anna Kock (nunca abordar) e potencial da loja pelo CNPJ. Aplicada em 2026-12-17.
create table if not exists clientes_anna_kock (
  id bigint generated always as identity primary key,
  cnpj text, nome text not null, nome_normalizado text not null, cidade text, cidade_normalizada text,
  telefone text, instagram text,
  situacao text not null default 'ativo' check (situacao in ('ativo','inativo')),
  ultima_compra date, origem text not null default 'lista do time de vendas', carregado_em timestamptz not null default now());
create index if not exists clientes_ak_cnpj on clientes_anna_kock (left(cnpj,8));
create index if not exists clientes_ak_nome on clientes_anna_kock (nome_normalizado, cidade_normalizada);
alter table clientes_anna_kock enable row level security;
alter table leads add column if not exists porte text, add column if not exists capital_social numeric,
  add column if not exists abertura date, add column if not exists simples_mei text, add column if not exists potencial text,
  add column if not exists potencial_motivo text, add column if not exists cliente_concorrente text;
create or replace function eh_cliente_anna_kock(p_lead bigint) returns text language sql stable as $$
  select 'Ja e cliente Anna Kock ('||c.situacao||'): '||c.nome||coalesce(' - '||c.cidade,'')
  from leads l join clientes_anna_kock c on (
       (l.cnpj is not null and c.cnpj is not null and left(l.cnpj,8)=left(c.cnpj,8))
    or (l.nome_normalizado=c.nome_normalizado and l.cidade_normalizada=c.cidade_normalizada)
    or (c.telefone is not null and exists(select 1 from canais k where k.lead_id=l.id and k.tipo in ('telefone','whatsapp') and right(regexp_replace(k.valor,'\D','','g'),8)=right(regexp_replace(c.telefone,'\D','','g'),8)))
    or (c.instagram is not null and exists(select 1 from canais k where k.lead_id=l.id and k.tipo='instagram' and lower(k.valor)=lower('@'||ltrim(c.instagram,'@')))))
  where l.id=p_lead limit 1 $$;
