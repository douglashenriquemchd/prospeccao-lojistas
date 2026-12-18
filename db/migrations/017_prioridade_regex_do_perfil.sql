-- atualizar_prioridades: a palavra do produto no nome da loja passa a vir do perfil da empresa
-- (perfil_ativo(1) -> perfil.textos.regex_produto_no_nome), com o regex antigo como reserva.
-- Pode vir tambem no proprio bloco de pesos: p->>'regex_produto_no_nome'.
do $m$
declare d text;
begin
  select pg_get_functiondef(p.oid) into d from pg_proc p where proname = 'atualizar_prioridades' and prokind = 'f';
  if position('rx_nome' in d) > 0 then return; end if;
  d := replace(d, 'declare r record;',
    'declare rx_nome text := coalesce(p->>''regex_produto_no_nome'', perfil_ativo(1)#>>''{perfil,textos,regex_produto_no_nome}'', ''(pijama|sleep|camisola|dormir|homewear)'');' || chr(10) || '  r record;');
  d := replace(d, 'if r.nome ~* ''(pijama|sleep|camisola|dormir|homewear)'' then', 'if r.nome ~* rx_nome then');
  if position('r.nome ~* rx_nome' in d) = 0 then raise exception 'trecho do regex nao encontrado'; end if;
  execute d;
end $m$;
