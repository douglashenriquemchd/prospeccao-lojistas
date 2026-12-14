-- Situacao de cada agente, mostrada no escritorio 3D. Cada agente atualiza a sua linha ao terminar.
create table if not exists estado_agentes (
  agente        text primary key,
  situacao      text not null default 'ocioso'
                check (situacao in ('trabalhando','aguardando','pausado','bloqueado','ocioso')),
  detalhe       text,
  atualizado_em timestamptz not null default now()
);
alter table estado_agentes enable row level security;
