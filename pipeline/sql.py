"""Gera SQL idempotente para o banco (Supabase/Postgres) a partir dos resultados das etapas.

Os scripts nao tem senha do banco: eles escrevem um arquivo .sql e o agente o executa pela
ferramenta do Supabase (execute_sql). Cada arquivo e uma transacao e registra a etapa no
historico de status (set local pipeline.etapa).
"""
import json


def q(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


class Lote:
    def __init__(self, etapa):
        self.etapa = etapa
        self.linhas = ["begin;", f"set local pipeline.etapa = {q(etapa)};"]

    def add(self, sql):
        self.linhas.append(sql.rstrip(";") + ";")

    def lead_ref(self, cnpj=None, lead_id=None):
        return str(int(lead_id)) if lead_id else f"(select id from leads where cnpj = {q(cnpj)})"

    def evidencia(self, campo, valor, fonte, cnpj=None, lead_id=None):
        ref = self.lead_ref(cnpj, lead_id)
        self.add(f"insert into evidencias (lead_id, etapa, campo, valor, fonte) select {ref}, {q(self.etapa)}, "
                 f"{q(campo)}, {q(valor)}, {q(fonte)} where {ref} is not null")

    def canal(self, tipo, valor, origem, verificado, cnpj=None, lead_id=None, detalhe=None, original=None):
        ref = self.lead_ref(cnpj, lead_id)
        self.add("insert into canais (lead_id, tipo, valor, valor_original, detalhe, origem, verificado) "
                 f"select {ref}, {q(tipo)}, {q(valor)}, {q(original)}, {q(detalhe)}, {q(origem)}, {q(verificado)} "
                 f"where {ref} is not null on conflict (lead_id, tipo, valor) do nothing")

    def atualizar(self, campos, cnpj=None, lead_id=None, so_se_status=None):
        sets = ", ".join(f"{k} = {q(v)}" for k, v in campos.items())
        cond = f"id = {self.lead_ref(cnpj, lead_id)}"
        if so_se_status:
            cond += " and status in (" + ", ".join(q(s) for s in so_se_status) + ")"
        # opt-out bloqueia qualquer avanco: por CNPJ, por nome+cidade e por qualquer canal do lead
        cond += (" and not exists (select 1 from opt_out o where (o.tipo = 'cnpj' and o.valor = leads.cnpj)"
                 " or (o.tipo = 'nome_cidade' and o.valor = leads.nome_normalizado || '|' || leads.cidade_normalizada)"
                 " or exists (select 1 from canais c where c.lead_id = leads.id and c.valor = o.valor"
                 " and (o.tipo = c.tipo or (o.tipo = 'telefone' and c.tipo = 'whatsapp'))))")
        # CNPJ e unico: se outro lead ja tem esse CNPJ, nao grava (evita abortar o lote inteiro)
        if campos.get("cnpj"):
            cond += f" and not exists (select 1 from leads l2 where l2.cnpj = {q(campos['cnpj'])} and l2.id <> leads.id)"
        self.add(f"update leads set {sets} where {cond}")

    def execucao(self, lote_id, resumo, consumo=None):
        """Registra a execucao e, se houver, o consumo de cada recurso (tabela consumo).
        consumo: {"meta_graph": 12, "brasilapi": 15, ...}; recursos com 0 sao ignorados."""
        ins = (f"insert into execucoes (etapa, lote_id, resumo) values ({q(self.etapa)}, {q(lote_id)}, "
               f"{q(json.dumps(resumo, ensure_ascii=False))}::jsonb)")
        itens = [(r, int(n)) for r, n in (consumo or {}).items() if n]
        if not itens:
            self.add(ins); return
        vals = ", ".join(f"({q(r)}, {n})" for r, n in itens)
        self.add(f"with e as ({ins} returning id) insert into consumo (execucao_id, etapa, lote_id, recurso, unidades) "
                 f"select e.id, {q(self.etapa)}, {q(lote_id)}, v.r, v.n from e, (values {vals}) v(r, n)")

    def salvar(self, caminho):
        open(caminho, "w", encoding="utf-8").write("\n".join(self.linhas + ["commit;"]) + "\n")
        return caminho
