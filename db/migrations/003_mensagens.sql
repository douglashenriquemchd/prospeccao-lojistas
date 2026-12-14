-- Etapas 5 e 6: rascunhos de mensagem, aprovacao humana e registro de envio/resposta.
create table if not exists mensagens (
    id            bigint generated always as identity primary key,
    lead_id       bigint not null references leads(id),
    lote_id       text not null references lotes(id),
    modelo        text not null,                 -- id do modelo em config/mensagens
    sequencia     smallint not null default 0,   -- 0 = primeira mensagem; 1..3 = follow-ups
    texto         text not null,
    para          text not null,                 -- numero E.164 (so whatsapp confirmado)
    status        text not null default 'rascunho'
                  check (status in ('rascunho','aprovada','enviada','erro','cancelada')),
    criado_em     timestamptz not null default now(),
    aprovada_em   timestamptz,
    enviada_em    timestamptz,
    id_externo    text,                          -- id da mensagem no provedor (WhatsApp Cloud API)
    erro          text,
    resposta      text,
    respondida_em timestamptz,
    unique (lead_id, sequencia)
);
alter table mensagens enable row level security;
create index if not exists mensagens_lote_status on mensagens (lote_id, status);
