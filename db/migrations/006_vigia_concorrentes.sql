-- Vigia diaria dos concorrentes (Analista de concorrentes, etapa 8).
-- marcas_vigia: cada perfil de marca acompanhado, com ritmo e rendimento.
-- citacoes_concorrentes: cada @ citado nos posts das marcas, com a classificacao (loja ou nao) e o lead gerado.
create table if not exists marcas_vigia (
  instagram           text primary key,
  marca               text not null,
  ritmo               text not null default 'diario' check (ritmo in ('diario','semanal','pausado')),
  ultimo_post_em      timestamptz,
  ultima_leitura_em   timestamptz,
  leituras            integer not null default 0,
  citacoes            integer not null default 0,
  lojas_encontradas   integer not null default 0,
  observacao          text
);
alter table marcas_vigia enable row level security;

create table if not exists citacoes_concorrentes (
  id              bigserial primary key,
  marca_instagram text not null references marcas_vigia(instagram),
  handle          text not null,
  trecho          text,
  link            text,
  post_em         timestamptz,
  encontrado_em   timestamptz not null default now(),
  classificacao   text not null default 'a verificar'
                  check (classificacao in ('a verificar','loja','loja_da_marca','nao_loja','outra_marca')),
  cidade          text,
  uf              text,
  motivo          text,
  lead_id         bigint references leads(id),
  unique (marca_instagram, handle, link)
);
create index if not exists citacoes_handle_idx on citacoes_concorrentes (handle);
alter table citacoes_concorrentes enable row level security;

insert into marcas_vigia (instagram, marca) values
  ('corcomamor','Cor com Amor'), ('lualuaoficial','Lua Lua'), ('mensageirodossonhos','Mensageiro dos Sonhos'),
  ('mds.atacado','Mensageiro dos Sonhos'), ('sensarehomewear','Sensare'), ('sleephomewear','Sleep Homewear'),
  ('robe.belle','Robe Belle'), ('bitesleepwear','Bite Sleepwear')
on conflict (instagram) do nothing;
