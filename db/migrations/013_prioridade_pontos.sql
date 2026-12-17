-- Prioridade 0-100 (aprovada em 17/12/2026): fit 50 + potencial 30 + sinal de compra 20.
-- Pesos em config/icp.json -> prioridade. O Maestro chama atualizar_prioridades(<bloco>) ao fim de cada rodada.
-- A coluna antiga leads.prioridade (boolean, marca do Cacador) continua como estava.
comment on column leads.prioridade is 'Marca do Cacador/coleta: lead de termo forte (sim/nao).';
alter table leads add column if not exists prioridade_pontos smallint, add column if not exists prioridade_detalhe jsonb;
comment on column leads.prioridade_pontos is 'Prioridade 0-100 (fit 50 + potencial 30 + sinal de compra 20). Ordena as filas.';
comment on column leads.prioridade_detalhe is 'Composicao da prioridade: partes e motivos.';
create index if not exists leads_prioridade_pontos_idx on leads (prioridade_pontos desc nulls last) where status <> 'descartado';

create or replace function faixa_pontos(v numeric, faixas jsonb) returns int language sql immutable set search_path = public as $$
  select coalesce((select (f->>1)::int from jsonb_array_elements(faixas) f
    where v is not null and v >= (f->>0)::numeric order by (f->>0)::numeric desc limit 1), 0) $$;

create or replace function atualizar_prioridades(p jsonb) returns int language plpgsql set search_path = public as $$
declare r record; fit numeric; pot int; comp int; itens jsonb; n int := 0;
  seg numeric; aval numeric; ppij int; gm text; pts numeric; est boolean; v int;
  fmax numeric := (p->'fit'->>'max')::numeric;
  emax numeric := (p->'fit'->>'estimativa_max')::numeric;
  epts numeric := (p->'fit'->>'estimativa_pontos_prefiltro_para_max')::numeric;
begin
  for r in select l.*, re.pontos pre, re.endereco end_rfb from leads l
           left join receita_estab re on re.cnpj = l.cnpj where l.status <> 'descartado' loop
    itens := '[]'::jsonb; gm := null; seg := null; ppij := null;
    -- FIT
    est := r.nota_fit is null;
    if not est then
      fit := round(least(r.nota_fit, 10) / 10.0 * fmax);
      itens := itens || jsonb_build_object('parte','fit','pontos',fit,'motivo','nota de fit '||r.nota_fit||'/10');
    else
      pts := coalesce(r.pre, 0);
      fit := round(least(pts, epts) / epts * emax);
      itens := itens || jsonb_build_object('parte','fit','pontos',fit,'motivo','estimado: Instagram ainda nao analisado (pre-filtro '||pts||' pts)');
    end if;
    -- POTENCIAL
    pot := coalesce((p->'potencial'->'porte_receita'->>r.potencial)::int, (p->'potencial'->'porte_receita'->>'sem_dado')::int);
    itens := itens || jsonb_build_object('parte','potencial','pontos',pot,'motivo','porte, tempo e capital (Receita): '||coalesce(r.potencial,'sem dado'));
    select e.valor into gm from evidencias e where e.lead_id = r.id and e.campo = 'google_maps' order by e.id desc limit 1;
    if (coalesce(r.end_rfb,'')||' '||coalesce(gm,'')) ~* 'shopping' then
      v := (p->'potencial'->'ponto'->>'shopping')::int; pot := pot + v;
      itens := itens || jsonb_build_object('parte','potencial','pontos',v,'motivo','loja em shopping');
    elsif coalesce(r.end_rfb,'') ~* '\m(loja|lj|sala|box|galeria|quiosque)\M' then
      v := (p->'potencial'->'ponto'->>'loja_ou_sala_comercial')::int; pot := pot + v;
      itens := itens || jsonb_build_object('parte','potencial','pontos',v,'motivo','ponto comercial (loja ou sala)');
    end if;
    select substring(e.valor from '"seguidores": *(\d+)')::numeric, substring(e.valor from '"posts_com_pijama": *(\d+)')::int
      into seg, ppij from evidencias e where e.lead_id = r.id and e.campo = 'instagram_bio' order by e.id desc limit 1;
    v := faixa_pontos(seg, p->'potencial'->'seguidores_instagram');
    if v > 0 then pot := pot + v;
      itens := itens || jsonb_build_object('parte','potencial','pontos',v,'motivo',seg||' seguidores no Instagram'); end if;
    aval := substring(gm from 'avaliacoes (\d+)')::numeric;
    v := faixa_pontos(aval, p->'potencial'->'avaliacoes_google_maps');
    if v > 0 then pot := pot + v;
      itens := itens || jsonb_build_object('parte','potencial','pontos',v,'motivo',aval||' avaliacoes no Google Maps'); end if;
    pot := least(pot, (p->'potencial'->>'max')::int);
    -- SINAL DE COMPRA
    comp := 0;
    if r.cliente_concorrente is not null then
      v := (p->'sinal_de_compra'->>'revende_marca_de_pijama')::int; comp := comp + v;
      itens := itens || jsonb_build_object('parte','compra','pontos',v,'motivo','ja revende '||r.cliente_concorrente);
    elsif r.origem_registro ilike 'concorrente:%' then
      v := (p->'sinal_de_compra'->>'citada_por_concorrente')::int; comp := comp + v;
      itens := itens || jsonb_build_object('parte','compra','pontos',v,'motivo','citada por marca de pijama');
    end if;
    if r.vende_pijama ~* '^(sim|provavel)' then  -- aceita variantes como 'sim (camisola)'
      v := (p->'sinal_de_compra'->'vende_pijama'->>lower(substring(r.vende_pijama from '^(\w+)')))::int; comp := comp + v;
      itens := itens || jsonb_build_object('parte','compra','pontos',v,'motivo','vende pijama: '||r.vende_pijama);
    end if;
    if r.nome ~* '(pijama|sleep|camisola|dormir|homewear)' then
      v := (p->'sinal_de_compra'->>'pijama_no_nome')::int; comp := comp + v;
      itens := itens || jsonb_build_object('parte','compra','pontos',v,'motivo','pijama no nome da loja');
    end if;
    if coalesce(ppij,0) >= 3 then
      v := (p->'sinal_de_compra'->>'posts_com_pijama_3_ou_mais')::int; comp := comp + v;
      itens := itens || jsonb_build_object('parte','compra','pontos',v,'motivo',ppij||' posts com pijama');
    end if;
    comp := least(comp, (p->'sinal_de_compra'->>'max')::int);
    update leads set prioridade_pontos = least(100, fit + pot + comp)::smallint,
      prioridade_detalhe = jsonb_build_object('total', least(100, fit + pot + comp), 'fit', fit, 'potencial', pot,
        'compra', comp, 'fit_estimado', est, 'itens', itens, 'em', now())
      where id = r.id;
    n := n + 1;
  end loop;
  update leads set prioridade_pontos = null, prioridade_detalhe = null where status = 'descartado' and prioridade_pontos is not null;
  return n;
end $$;
