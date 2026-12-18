-- Limites e cotas no escritorio (18/12/2026): uso de hoje, do mes e da ultima hora por recurso,
-- a partir da tabela consumo (e das execucoes da busca na web), e o gasto acima da cota gratuita.
-- Os tetos ficam em config/maestro.json (limites_por_etapa) e sao injetados na pagina no build.
create or replace function public.limites_uso(p_empresa bigint default 1)
returns jsonb language sql stable set search_path = public as $$
  with agora as (select now() at time zone 'America/Sao_Paulo' as l),
  c as (
    select recurso,
      coalesce(sum(unidades) filter (where (registrado_em at time zone 'America/Sao_Paulo')::date = (select l::date from agora)),0) hoje,
      coalesce(sum(unidades) filter (where date_trunc('month', registrado_em at time zone 'America/Sao_Paulo') = date_trunc('month',(select l from agora))),0) mes,
      coalesce(sum(unidades) filter (where registrado_em > now() - interval '1 hour'),0) hora,
      max(registrado_em) ult
    from consumo where empresa_id = p_empresa group by recurso),
  w as (
    select coalesce(sum((resumo->>'buscas')::int) filter (where (executado_em at time zone 'America/Sao_Paulo')::date = (select l::date from agora)),0) hoje,
           coalesce(sum((resumo->>'buscas')::int) filter (where date_trunc('month', executado_em at time zone 'America/Sao_Paulo') = date_trunc('month',(select l from agora))),0) mes,
           max(executado_em) ult
    from execucoes where etapa = 'busca_web' and empresa_id = p_empresa and resumo ? 'buscas')
  select jsonb_build_object(
    'em', now(),
    'recursos', coalesce((select jsonb_object_agg(c.recurso, jsonb_build_object('hoje',c.hoje,'mes',c.mes,'hora',c.hora,'ult',c.ult)) from c),'{}'::jsonb)
                || jsonb_build_object('busca_web', (select jsonb_build_object('hoje',hoje,'mes',mes,'hora',0,'ult',ult) from w)),
    'custo_mes', (select coalesce(jsonb_agg(jsonb_build_object('recurso',p.recurso,'moeda',p.moeda,
                    'valor', round(greatest(0, coalesce(c.mes,0) - coalesce(p.cota_gratuita_mes,0)) * coalesce(p.preco_por_mil,0) / 1000.0, 2))),'[]'::jsonb)
                  from precos_recursos p left join c on c.recurso = p.recurso)
  );
$$;
grant execute on function public.limites_uso(bigint) to authenticated, service_role;
