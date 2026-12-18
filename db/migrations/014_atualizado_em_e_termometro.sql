-- 1) atualizado_em = ultima vez que um AGENTE mexeu na loja. O recalculo da prioridade nao conta.
create or replace function public.tocar_atualizado_em() returns trigger language plpgsql set search_path to '' as $$
begin
  if (to_jsonb(new) - array['prioridade_pontos','prioridade_detalhe','atualizado_em'])
     is not distinct from (to_jsonb(old) - array['prioridade_pontos','prioridade_detalhe','atualizado_em']) then
    new.atualizado_em := old.atualizado_em;   -- so mudou a prioridade: mantem a data
  else
    new.atualizado_em := now();
  end if;
  return new;
end $$;

-- 2) Recupera a data real (17/12/2026): o primeiro calculo da prioridade tinha tocado todas as lojas.
update public.leads l set atualizado_em = greatest(l.criado_em,
    (select max(e.registrado_em) from public.evidencias e where e.lead_id = l.id and e.campo <> 'potencial'),
    (select max(h.registrado_em) from public.historico_status h where h.lead_id = l.id),
    (select max(c.coletado_em) from public.canais c where c.lead_id = l.id),
    (select max(greatest(m.criado_em, m.aprovada_em, m.enviada_em, m.respondida_em)) from public.mensagens m where m.lead_id = l.id))
  where l.atualizado_em >= '2026-12-17 23:00+00';

-- 3) Termometro de qualidade: 5 medidores (verde/amarelo/vermelho) e nota 0-100. Faixas em config/maestro.json -> termometro.
create or replace function public.termometro(p jsonb) returns jsonb language plpgsql stable set search_path to public as $$
declare q int; d int; at int; par int; conf int; ex int; er int; pl numeric; env int; resp int;
  meds jsonb := '[]'::jsonb; total int := 0; cor text; v numeric; dias int := coalesce((p->'fluxo'->>'dias_parada')::int, 3);
begin
  select count(*) filter (where status in ('qualificado','com_whatsapp','pronto_para_envio','enviado','respondeu','pedido')),
         count(*) filter (where status = 'descartado'),
         count(*) filter (where status in ('bruto','validado','qualificado','com_whatsapp')),
         count(*) filter (where status in ('bruto','validado','qualificado','com_whatsapp') and atualizado_em < now() - make_interval(days => dias)
                          and coalesce(proxima_acao,'') !~* '^conta-chave'),
         count(*) filter (where status in ('qualificado','com_whatsapp','pronto_para_envio','enviado','respondeu','pedido') and whatsapp_status = 'confirmado')
    into q, d, at, par, conf from leads;
  select count(*), count(*) filter (where resumo ? 'erro') into ex, er from execucoes where executado_em > now() - interval '7 days';
  select coalesce(sum(unidades),0) into pl from consumo where recurso = 'google_places'
    and (registrado_em at time zone 'America/Sao_Paulo') >= date_trunc('month', now() at time zone 'America/Sao_Paulo');
  select count(*) filter (where enviada_em is not null), count(*) filter (where respondida_em is not null) into env, resp from mensagens;

  -- maior e melhor
  v := case when q + d > 0 then round(100.0 * q / (q + d)) end;
  cor := case when v is null then 'cinza' when v >= (p->'acerto'->>'verde')::numeric then 'verde' when v >= (p->'acerto'->>'amarelo')::numeric then 'amarelo' else 'vermelho' end;
  meds := meds || jsonb_build_object('id','acerto','nome','Acerto','valor',v,'texto',q||' qualificadas de '||(q+d)||' analisadas','cor',cor,
    'acao','Muitas descartadas: rever o pre-filtro do Cacador e as palavras do nome.');
  -- menor e melhor
  v := case when at > 0 then round(100.0 * par / at) end;
  cor := case when v is null then 'cinza' when v <= (p->'fluxo'->>'verde')::numeric then 'verde' when v <= (p->'fluxo'->>'amarelo')::numeric then 'amarelo' else 'vermelho' end;
  meds := meds || jsonb_build_object('id','fluxo','nome','Fluxo','valor',v,'texto',par||' de '||at||' lojas sem andar ha '||dias||'+ dias','cor',cor,
    'acao','Fila parada: o gargalo costuma ser a cota do Google Maps (Localizador); priorizar as de nota mais alta.');
  v := case when q > 0 then round(100.0 * conf / q) end;
  cor := case when v is null then 'cinza' when v >= (p->'contato'->>'verde')::numeric then 'verde' when v >= (p->'contato'->>'amarelo')::numeric then 'amarelo' else 'vermelho' end;
  meds := meds || jsonb_build_object('id','contato','nome','Contato','valor',v,'texto',conf||' de '||q||' qualificadas com WhatsApp confirmado','cor',cor,
    'acao','Pouco WhatsApp confirmado: buscar o numero no site e no Google Maps das qualificadas.');
  v := round(100.0 * pl / coalesce((p->'custo'->>'limite_places_mes')::numeric, 900));
  cor := case when v <= (p->'custo'->>'verde')::numeric then 'verde' when v <= (p->'custo'->>'amarelo')::numeric then 'amarelo' else 'vermelho' end;
  meds := meds || jsonb_build_object('id','custo','nome','Custo','valor',v,'texto',pl||' buscas no Google Maps neste mes (cota gratuita)','cor',cor,
    'acao','Perto do teto da cota gratuita: segurar o Cacador do Maps ate o mes virar.');
  v := case when ex > 0 then round(100.0 * (ex - er) / ex) end;
  cor := case when v is null then 'cinza' when v >= (p->'saude'->>'verde')::numeric then 'verde' when v >= (p->'saude'->>'amarelo')::numeric then 'amarelo' else 'vermelho' end;
  meds := meds || jsonb_build_object('id','saude','nome','Saude','valor',v,'texto',(ex-er)||' de '||ex||' execucoes sem erro (7 dias)','cor',cor,
    'acao','Falhas seguidas: abrir as execucoes com erro e corrigir a etapa.');
  if env > 0 then
    v := round(100.0 * resp / env);
    cor := case when v >= (p->'depois_do_envio'->'resposta'->>'verde')::numeric then 'verde' when v >= (p->'depois_do_envio'->'resposta'->>'amarelo')::numeric then 'amarelo' else 'vermelho' end;
    meds := meds || jsonb_build_object('id','resposta','nome','Resposta','valor',v,'texto',resp||' respostas de '||env||' enviadas','cor',cor,
      'acao','Poucas respostas: rever o publico do lote antes de mudar a mensagem.');
  end if;
  select coalesce(round(avg(case m->>'cor' when 'verde' then 100 when 'amarelo' then 50 else 0 end)),0)::int into total
    from jsonb_array_elements(meds) m where m->>'cor' <> 'cinza';
  return jsonb_build_object('nota', total,
    'cor', case when total >= 75 then 'verde' when total >= 45 then 'amarelo' else 'vermelho' end,
    'medidores', meds, 'em', now());
end $$;
