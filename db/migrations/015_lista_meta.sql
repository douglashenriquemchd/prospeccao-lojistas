-- Lista de clientes para a Meta (publico personalizado / exclusao).
-- Formato do Gerenciador de Anuncios: phone, email, ct, st, zip, country (padronizados).
-- So dados da loja (canais e Receita); nada vai para o git; cada exportacao fica em execucoes.

create or replace function meta_ct(t text) returns text language sql immutable as $$
  select regexp_replace(lower(translate(coalesce(t,''),
    'ÁÀÂÃÄáàâãäÉÈÊËéèêëÍÌÎÏíìîïÓÒÔÕÖóòôõöÚÙÛÜúùûüÇçÑñ',
    'AAAAAaaaaaEEEEeeeeIIIIiiiiOOOOOoooooUUUUuuuuCcNn')), '[^a-z]', '', 'g')
$$;

create or replace function meta_fone(t text) returns text language sql immutable as $$
  select case
    when d ~ '^55[1-9][0-9]{9,10}$' then d
    when d ~ '^[1-9][0-9]{9,10}$' then '55'||d
    else null end
  from (select regexp_replace(coalesce(t,''), '\D', '', 'g') d) x
$$;

create or replace function lista_meta(p_tipo text, p_pessoais boolean default true) returns jsonb
language plpgsql stable as $$
declare
  dominios_pessoais text[] := array['gmail.com','hotmail.com','outlook.com','live.com','yahoo.com','yahoo.com.br',
    'bol.com.br','uol.com.br','terra.com.br','icloud.com','msn.com','ig.com.br','globo.com','hotmail.com.br','outlook.com.br'];
  r jsonb;
begin
  if p_tipo not in ('qualificadas','ativas','exclusao') then
    raise exception 'tipo invalido: %', p_tipo;
  end if;

  if p_tipo = 'exclusao' then
    with base as (
      -- clientes atuais da Anna Kock
      select meta_fone(c.telefone) f1, null::text f2, null::text em, meta_ct(c.cidade) ct, 'clientes' de
        from clientes_anna_kock c
      union all
      -- quem ja virou pedido no funil
      select (select meta_fone(valor) from canais k where k.lead_id=l.id and k.tipo in ('whatsapp','telefone') order by (k.tipo='whatsapp') desc, k.id limit 1),
             null, (select lower(trim(valor)) from canais k where k.lead_id=l.id and k.tipo='email' order by k.id limit 1),
             meta_ct(l.cidade), 'pedido'
        from leads l where l.status = 'pedido'
      union all
      -- pedidos de SAIR
      select case when o.tipo in ('telefone','whatsapp') then meta_fone(o.valor) end, null,
             case when o.tipo = 'email' then lower(trim(o.valor)) end, '', 'opt_out'
        from opt_out o
    )
    select jsonb_build_object('tipo', p_tipo,
      'linhas', coalesce(jsonb_agg(jsonb_build_object('phone1',f1,'phone2',f2,'email',em,'ct',nullif(ct,''),
                 'st', case when ct<>'' then 'sc' end, 'zip', null, 'country','br','pessoal',false)), '[]'::jsonb),
      'total', count(*), 'com_tel', count(f1), 'com_email', count(em), 'pessoais', 0,
      'origem', jsonb_build_object('clientes', count(*) filter (where de='clientes'),
                                   'pedido', count(*) filter (where de='pedido'),
                                   'opt_out', count(*) filter (where de='opt_out')))
      into r from base where f1 is not null or em is not null;
    return r;
  end if;

  with alvo as (
    select l.* from leads l
     where l.cnpj is not null and l.cnpj_situacao = 'ATIVA'
       and eh_cliente_anna_kock(l.id) is null
       and case when p_tipo = 'qualificadas'
                then l.status in ('qualificado','com_whatsapp','pronto_para_envio','enviado','respondeu')
                else l.status not in ('descartado','pedido') end
  ), fones as (
    select a.id, array_agg(distinct f order by f) fs from alvo a
      join lateral (select meta_fone(k.valor) f from canais k where k.lead_id=a.id and k.tipo in ('whatsapp','telefone')
                    union select meta_fone(re.telefone) from receita_estab re where re.cnpj=a.cnpj) x on x.f is not null
     where not exists (select 1 from opt_out o where o.tipo in ('telefone','whatsapp') and meta_fone(o.valor) = x.f)
     group by a.id
  ), emails as (
    select a.id, min(e) em from alvo a
      join lateral (select lower(trim(k.valor)) e from canais k where k.lead_id=a.id and k.tipo='email'
                    union select lower(trim(re.email)) from receita_estab re where re.cnpj=a.cnpj) x on x.e like '%_@_%.__%'
     where not exists (select 1 from opt_out o where o.tipo='email' and lower(trim(o.valor)) = x.e)
     group by a.id
  ), linhas as (
    select a.id, a.prioridade_pontos pp, f.fs[1] f1, f.fs[2] f2, e.em,
           split_part(e.em,'@',2) = any(dominios_pessoais) pessoal,
           meta_ct(a.cidade) ct, lower(coalesce(a.uf,'sc')) st,
           (select regexp_replace(re.cep,'\D','','g') from receita_estab re where re.cnpj=a.cnpj limit 1) zip
      from alvo a left join fones f on f.id=a.id left join emails e on e.id=a.id
  ), finais as (
    select id, pp, f1, f2, case when pessoal and not p_pessoais then null else em end em, coalesce(pessoal,false) pessoal, ct, st, zip
      from linhas
  )
  select jsonb_build_object('tipo', p_tipo,
    'linhas', coalesce(jsonb_agg(jsonb_build_object('phone1',f1,'phone2',f2,'email',em,'ct',nullif(ct,''),'st',st,
               'zip',zip,'country','br','pessoal',pessoal) order by pp desc nulls last, id), '[]'::jsonb),
    'total', count(*), 'com_tel', count(f1), 'com_email', count(em),
    'pessoais', count(*) filter (where pessoal), 'minimo', 100)
    into r from finais where f1 is not null or em is not null;
  return r;
end $$;

comment on function lista_meta(text, boolean) is
  'Lista de clientes no formato da Meta: qualificadas | ativas | exclusao. So lojas com CNPJ ativo; tira clientes Anna Kock e opt-out.';

-- registro LGPD de cada exportacao (chamado pelo escritorio depois de salvar o arquivo)
create or replace function registrar_lista_meta(p_tipo text, p_linhas int, p_pessoais boolean) returns void
language sql as $$
  insert into execucoes(etapa, lote_id, resumo)
  values ('lista_meta', null, jsonb_build_object('tipo', p_tipo, 'linhas', p_linhas, 'emails_pessoais', p_pessoais,
          'destino', 'arquivo baixado no escritorio para o Gerenciador de Anuncios da Meta'));
$$;
