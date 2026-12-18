-- Tela de perfil no escritorio: o humano edita palavras e atividades sem mexer em arquivo.
-- Base = perfil.json da empresa (versionado em perfis_icp pelo perfil.py --sql).
-- Ajustes do escritorio ficam em perfil_ajustes (caminho -> valor) e valem por cima da base:
--   perfil_ativo() ja devolve a base com os ajustes; os scripts recebem os ajustes pelo Maestro
--   (perfil_ajustes_json -> arquivo -> variavel PERFIL_AJUSTES lida por pipeline/perfil.py).
-- Toda mudanca fica em perfil_ajustes_hist (antes, depois, quem, quando).

create table if not exists cnaes (codigo text primary key, descricao text not null);
comment on table cnaes is 'Tabela de atividades (CNAE) da Receita Federal, arquivo Cnaes.zip dos dados abertos do CNPJ';

create table if not exists perfil_ajustes (
  empresa_id bigint not null references empresas(id),
  caminho text not null,
  valor jsonb not null,
  atualizado_em timestamptz not null default now(),
  atualizado_por text not null default 'escritorio',
  primary key (empresa_id, caminho));

create table if not exists perfil_ajustes_hist (
  id bigserial primary key,
  empresa_id bigint not null references empresas(id),
  caminho text not null,
  antes jsonb, depois jsonb,
  autor text not null default 'escritorio',
  em timestamptz not null default now());

create or replace function sem_acento(t text) returns text language sql immutable as $$
  select translate(t, 'áàâãäéèêëíìîïóòôõöúùûüçñÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑ', 'aaaaaeeeeiiiiooooouuuucnAAAAAEEEEIIIIOOOOOUUUUCN') $$;

-- Campos que o escritorio pode editar e o tipo de cada um
create or replace function perfil_campos_editaveis() returns jsonb language sql immutable as $$
  select '{
    "perfil.produto.nome": "texto",
    "perfil.produto.rotulo": "texto",
    "perfil.receita.cnaes_alvo": "cnaes",
    "perfil.receita.cnaes_concorrentes": "cnaes",
    "perfil.receita.palavras_nome": "maiusculas",
    "perfil.textos.palavras_produto": "minusculas",
    "perfil.textos.palavras_produto_nome": "minusculas",
    "perfil.maps.termos_busca": "frases",
    "icp.palavras_chave_nome.forte.termos": "minusculas",
    "icp.palavras_chave_nome.medio.termos": "minusculas",
    "icp.palavras_chave_nome.fraco.termos": "minusculas",
    "icp.sinais_cadastro.palavras_negativas_nome.termos": "minusculas",
    "icp.exclusao_redes_conhecidas.termos": "minusculas"
  }'::jsonb $$;

create or replace function perfil_ajustes_json(p_empresa bigint default 1) returns jsonb language sql stable as $$
  select coalesce(jsonb_object_agg(caminho, valor), '{}'::jsonb) from perfil_ajustes where empresa_id = p_empresa $$;

-- Base (arquivo) + ajustes do escritorio
create or replace function perfil_ativo(p_empresa bigint default 1) returns jsonb language plpgsql stable as $$
declare d jsonb; a record;
begin
  select documento into d from perfis_icp where empresa_id = p_empresa and ativo order by versao desc limit 1;
  if d is null then return null; end if;
  for a in select caminho, valor from perfil_ajustes where empresa_id = p_empresa order by caminho loop
    d := jsonb_set(d, string_to_array(a.caminho, '.'), a.valor, true);
  end loop;
  return d;
end $$;

-- Regex a partir de uma lista de palavras. Python (bio/posts): palavra curta inteira com \b.
create or replace function regex_de_palavras(p jsonb, p_limite_palavra boolean) returns text language sql immutable as $$
  select string_agg(case when p_limite_palavra and length(w) <= 4 and position(' ' in w) = 0
                         then '\b' || e || '\b' else e end, '|' order by w)
  from (select w, replace(regexp_replace(w, '([.^$*+?()\[\]{}|\\])', '\\\1', 'g'), ' ', ' ?') e
        from jsonb_array_elements_text(p) w) x $$;

create or replace function salvar_ajuste_perfil(p_empresa bigint, p_caminho text, p_valor jsonb, p_autor text default 'escritorio')
returns jsonb language plpgsql as $$
declare tipo text := perfil_campos_editaveis()->>p_caminho; v jsonb; antes jsonb; ruins text;
begin
  if tipo is null then raise exception 'campo % nao pode ser editado pelo escritorio', p_caminho; end if;
  select valor into antes from perfil_ajustes where empresa_id = p_empresa and caminho = p_caminho;
  if p_valor is null or p_valor = 'null'::jsonb then
    delete from perfil_ajustes where empresa_id = p_empresa and caminho = p_caminho;
    if p_caminho = 'perfil.textos.palavras_produto' then
      delete from perfil_ajustes where empresa_id = p_empresa and caminho = 'perfil.textos.regex_produto'; end if;
    if p_caminho = 'perfil.textos.palavras_produto_nome' then
      delete from perfil_ajustes where empresa_id = p_empresa and caminho = 'perfil.textos.regex_produto_no_nome'; end if;
    insert into perfil_ajustes_hist (empresa_id, caminho, antes, depois, autor) values (p_empresa, p_caminho, antes, null, p_autor);
    return perfil_tela(p_empresa);
  end if;
  if tipo = 'texto' then
    if jsonb_typeof(p_valor) <> 'string' or length(trim(p_valor #>> '{}')) not between 1 and 80 then
      raise exception 'texto de 1 a 80 letras'; end if;
    v := to_jsonb(trim(p_valor #>> '{}'));
  else
    if jsonb_typeof(p_valor) <> 'array' then raise exception 'esperava uma lista'; end if;
    select coalesce(jsonb_agg(x order by o), '[]'::jsonb) into v from (
      select x, min(o) o from (
        select case tipo when 'maiusculas' then upper(sem_acento(trim(t)))
                         when 'minusculas' then lower(sem_acento(trim(t)))
                         when 'cnaes' then regexp_replace(t, '\D', '', 'g')
                         else trim(t) end x, o
        from jsonb_array_elements_text(p_valor) with ordinality j(t, o)) y
      where x <> '' group by x) z;
    if jsonb_array_length(v) > 200 then raise exception 'no maximo 200 itens'; end if;
    if exists (select 1 from jsonb_array_elements_text(v) t where length(t) > 60) then raise exception 'cada item com no maximo 60 letras'; end if;
    if tipo = 'cnaes' then
      select string_agg(t, ', ') into ruins from jsonb_array_elements_text(v) t where not exists (select 1 from cnaes c where c.codigo = t);
      if ruins is not null then raise exception 'atividade (CNAE) nao existe: %', ruins; end if;
    end if;
    if jsonb_array_length(v) = 0 and p_caminho in ('perfil.receita.cnaes_alvo', 'perfil.textos.palavras_produto',
       'perfil.textos.palavras_produto_nome', 'perfil.maps.termos_busca', 'icp.palavras_chave_nome.forte.termos') then
      raise exception 'esta lista nao pode ficar vazia'; end if;
  end if;
  insert into perfil_ajustes (empresa_id, caminho, valor, atualizado_por) values (p_empresa, p_caminho, v, p_autor)
    on conflict (empresa_id, caminho) do update set valor = excluded.valor, atualizado_em = now(), atualizado_por = excluded.atualizado_por;
  if p_caminho = 'perfil.textos.palavras_produto' then
    insert into perfil_ajustes (empresa_id, caminho, valor, atualizado_por)
      values (p_empresa, 'perfil.textos.regex_produto', to_jsonb(regex_de_palavras(v, true)), p_autor)
      on conflict (empresa_id, caminho) do update set valor = excluded.valor, atualizado_em = now(); end if;
  if p_caminho = 'perfil.textos.palavras_produto_nome' then
    insert into perfil_ajustes (empresa_id, caminho, valor, atualizado_por)
      values (p_empresa, 'perfil.textos.regex_produto_no_nome', to_jsonb('(' || regex_de_palavras(v, false) || ')'), p_autor)
      on conflict (empresa_id, caminho) do update set valor = excluded.valor, atualizado_em = now(); end if;
  insert into perfil_ajustes_hist (empresa_id, caminho, antes, depois, autor) values (p_empresa, p_caminho, antes, v, p_autor);
  return perfil_tela(p_empresa);
end $$;

-- Tudo que a tela precisa: valor em vigor, valor do arquivo, se foi ajustado, descricao das atividades e historico
create or replace function perfil_tela(p_empresa bigint default 1) returns jsonb language plpgsql stable as $$
declare base jsonb; ef jsonb; v record; campos jsonb := '{}'::jsonb; orig jsonb; codigos text[];
begin
  select documento into base from perfis_icp where empresa_id = p_empresa and ativo order by versao desc limit 1;
  if base is null then return jsonb_build_object('erro', 'perfil ainda nao gravado no banco'); end if;
  -- listas que no arquivo existem so como regex
  base := jsonb_set(base, '{perfil,textos,palavras_produto}', coalesce(base #> '{perfil,textos,palavras_produto}',
    (select jsonb_agg(replace(replace(t, '\b', ''), ' ?', ' ')) from regexp_split_to_table(base #>> '{perfil,textos,regex_produto}', '\|') t)), true);
  base := jsonb_set(base, '{perfil,textos,palavras_produto_nome}', coalesce(base #> '{perfil,textos,palavras_produto_nome}',
    (select jsonb_agg(t) from regexp_split_to_table(trim(both '()' from base #>> '{perfil,textos,regex_produto_no_nome}'), '\|') t)), true);
  for v in select key from jsonb_each(perfil_campos_editaveis()) loop
    orig := base #> string_to_array(v.key, '.');
    ef := null;
    select valor into ef from perfil_ajustes where empresa_id = p_empresa and caminho = v.key;
    campos := campos || jsonb_build_object(v.key, jsonb_build_object('valor', coalesce(ef, orig), 'original', orig,
      'ajustado', ef is not null, 'tipo', perfil_campos_editaveis()->>v.key));
  end loop;
  select array_agg(distinct t) into codigos from (
    select jsonb_array_elements_text(campos->'perfil.receita.cnaes_alvo'->'valor') t
    union select jsonb_array_elements_text(campos->'perfil.receita.cnaes_concorrentes'->'valor')) x;
  return jsonb_build_object(
    'empresa', (select jsonb_build_object('id', id, 'slug', slug, 'nome', nome) from empresas where id = p_empresa),
    'versao', (select jsonb_build_object('versao', versao, 'em', criado_em, 'origem', origem) from perfis_icp where empresa_id = p_empresa and ativo order by versao desc limit 1),
    'ufs', base #> '{perfil,receita,ufs_ativas}',
    'campos', campos,
    'cnaes', (select coalesce(jsonb_object_agg(codigo, descricao), '{}'::jsonb) from cnaes where codigo = any(codigos)),
    'hist', (select coalesce(jsonb_agg(h order by h.em desc), '[]'::jsonb) from (
       select caminho, antes, depois, autor, em from perfil_ajustes_hist where empresa_id = p_empresa order by id desc limit 12) h));
end $$;

create or replace function buscar_cnae(p_texto text) returns jsonb language sql stable as $$
  select coalesce(jsonb_agg(jsonb_build_object('codigo', codigo, 'descricao', descricao) order by codigo), '[]'::jsonb)
  from (select codigo, descricao from cnaes
        where length(trim(p_texto)) >= 3 and ((regexp_replace(p_texto, '\D', '', 'g') <> '' and codigo like regexp_replace(p_texto, '\D', '', 'g') || '%')
           or (trim(p_texto) !~ '^[\d./-]+$' and lower(sem_acento(descricao)) like all (
                select '%' || w || '%' from regexp_split_to_table(lower(sem_acento(trim(p_texto))), '\s+') w where length(w) >= 3)))
        order by codigo limit 20) x $$;
