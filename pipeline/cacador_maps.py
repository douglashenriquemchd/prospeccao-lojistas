"""Etapa 1b - Cacador do Maps: acha lojas pela busca "<termo> em <cidade>" no Google Maps (Places).

Complementa o Cacador da Receita: pega lojas registradas com outro CNAE ou nome fantasia sem palavra de pijama.
Para cada lugar devolvido:
  - ignora predios (shopping, supermercado), lugares fechados, fora da cidade, fora do setor
    (colchao, movel, calcado), redes de marca propria/franquias, lojas proprias de concorrentes e as nossas marcas;
  - ja conhecido (mesmo telefone, mesmo @ ou nome igual na cidade) -> so registra o Maps na ficha, se faltar;
  - novo -> lead 'bruto' com origem "google_maps:busca ...", canais da ficha do Maps e a evidencia google_maps
    (assim o Localizador nao gasta outra busca com ele). CNPJ: so se telefone ou endereco baterem com a
    receita_estab; nome parecido vira "provavel" na observacao (nao inventa CNPJ).
Usa a MESMA cota do Localizador (places_api.py: 30/dia, 900/mes). Nao envia nada a ninguem. Gera SQL.

Uso:
  python3 pipeline/cacador_maps.py <conhecidos.json> <saida.sql> --cidade "Florianopolis" [--cidade ...]
        [--max-buscas N] [--lote LOTE] [--feitas feitas.json] [--teste respostas.json]
    --feitas: lista de textos ja buscados (resumo.buscas das execucoes anteriores do cacador_maps); sao pulados.
    conhecidos.json: {"leads": [{"id","cnpj","nome","cidade","telefones":[...],"instagram":[...],"tem_maps":bool}],
                      "receita": [{"cnpj","nome_fantasia","telefone","endereco","municipio"}]}
    --teste: arquivo {"<texto da busca>": [lugares]} no lugar do Google (testa sem gastar cota).
"""
import json, re, sys
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import normalizar_texto, normalizar_telefone
from sql import Lote, q
import places_api
from localizador import PREDIOS, similaridade_nome, endereco_bate, classificar_site, _ult8

RAIZ = Path(__file__).resolve().parent.parent
TERMOS_PADRAO = ["loja de pijamas", "moda intima e pijamas", "loja de lingerie", "pijamas e roupa de dormir"]
FORA_DO_SETOR = re.compile(r"colch|movei|moveis|calcad|sapat|cama mesa|enxova|farmac|otica|pet\b", re.I)
TIPOS_FORA = {"furniture_store", "shoe_store", "home_goods_store", "pharmacy", "drugstore", "pet_store",
              "electronics_store", "hardware_store", "jewelry_store"}


def _exclusoes():
    icp = json.loads((RAIZ / "config/icp.json").read_text(encoding="utf-8"))
    conc = json.loads((RAIZ / "config/concorrentes.json").read_text(encoding="utf-8"))
    redes = [normalizar_texto(t) for t in icp["exclusao_redes_conhecidas"]["termos"]]
    concorrentes = [(m["nome"], normalizar_texto(t)) for m in conc["marcas"] for t in m.get("termos_nome", [])]
    nossas = [normalizar_texto(t) for m in conc["marcas_proprias"] for t in m["termos_nome"]]
    return redes, concorrentes, nossas


def motivo_fora(lugar, cidade, excl):
    """Por que este lugar nao vira lead (ou None se pode virar)."""
    redes, concorrentes, nossas = excl
    nome = (lugar.get("displayName") or {}).get("text", "")
    n, end = normalizar_texto(nome), normalizar_texto(lugar.get("formattedAddress", ""))
    tipos = set(lugar.get("types") or [])
    if lugar.get("primaryType") in PREDIOS or not lugar.get("primaryType") or n in end:
        return "predio ou so endereco"
    if lugar.get("businessStatus") == "CLOSED_PERMANENTLY":
        return "fechada permanentemente"
    if normalizar_texto(cidade) not in end:
        return "fora da cidade"
    if FORA_DO_SETOR.search(n) or lugar.get("primaryType") in TIPOS_FORA or (tipos & TIPOS_FORA and "clothing_store" not in tipos):
        return "fora do setor"
    pal = f" {n} "
    if any(f" {t} " in pal for t in nossas):
        return "nossa marca"
    for marca, t in concorrentes:
        if f" {t} " in pal:
            return f"loja propria de concorrente ({marca})"
    if any(f" {t} " in pal for t in redes):
        return "rede de marca propria/franquia"
    return None


def ja_conhecido(lugar, cidade, leads):
    tel = _ult8(lugar.get("nationalPhoneNumber") or lugar.get("internationalPhoneNumber"))
    tipo, valor = classificar_site(lugar.get("websiteUri"))
    nome = (lugar.get("displayName") or {}).get("text", "")
    c = normalizar_texto(cidade)
    for l in leads:
        if tel and tel in {_ult8(t) for t in l.get("telefones") or []}:
            return l, "mesmo telefone"
        if tipo == "instagram" and valor in {h.lower() for h in l.get("instagram") or []}:
            return l, "mesmo Instagram"
        if normalizar_texto(l.get("cidade", "")) == c and similaridade_nome(l["nome"], nome) >= 0.85:
            return l, "mesmo nome na cidade"
    return None, None


def achar_cnpj(lugar, cidade, receita):
    """-> (cnpj, como) se telefone ou endereco batem; (None, 'provavel: ...') se so o nome parece."""
    tel = _ult8(lugar.get("nationalPhoneNumber") or "")
    nome = (lugar.get("displayName") or {}).get("text", "")
    end = lugar.get("formattedAddress", "")
    provavel = None
    for r in receita:
        if normalizar_texto(r.get("municipio", "")) not in ("", normalizar_texto(cidade)):
            continue
        if tel and tel == _ult8(r.get("telefone")):
            return r["cnpj"], "telefone igual ao do CNPJ"
        if endereco_bate(r.get("endereco"), end):
            return r["cnpj"], "endereco igual ao do CNPJ"
        if r.get("nome_fantasia") and similaridade_nome(r["nome_fantasia"], nome) >= 0.85:
            provavel = r["cnpj"]
    return None, (f"provavel: nome parecido com o CNPJ {provavel}" if provavel else None)


def main(conhecidos, saida, cidades, max_buscas=None, lote_id=None, teste=None, feitas=None):
    dados = json.load(open(conhecidos, encoding="utf-8"))
    leads, receita = dados.get("leads", []), dados.get("receita", [])
    respostas_teste = json.load(open(teste, encoding="utf-8")) if teste else None
    excl = _exclusoes()
    termos = json.loads((RAIZ / "config/maestro.json").read_text(encoding="utf-8"))["limites_por_etapa"] \
        .get("cacador_maps", {}).get("termos", TERMOS_PADRAO)
    hoje = date.today().isoformat()
    sql = Lote("cacador_maps")
    resumo = {"buscas_google": 0, "lugares": 0, "novos": 0, "novos_com_cnpj": 0, "ja_no_funil": 0,
              "maps_registrado_em_conhecido": 0, "fora": {}}
    vistos = set()
    ja_buscados = set(json.load(open(feitas, encoding="utf-8"))) if feitas else set()
    resumo["buscas"] = []
    feitas = 0
    for cidade in cidades:
        for termo in termos:
            if max_buscas is not None and feitas >= max_buscas:
                break
            texto = f"{termo} em {cidade} - SC"
            if texto in ja_buscados:
                continue
            try:
                lugares = respostas_teste.get(texto, []) if respostas_teste is not None else places_api.buscar(texto, page_size=20)
            except places_api.LimitePlaces as err:
                print(f"PARADO: {err}. As buscas restantes ficam para a proxima execucao.")
                max_buscas = feitas
                break
            feitas += 1
            resumo["buscas"].append(texto)
            fonte = f'Google Maps (Places API), busca "{texto}", {hoje}'
            for p in lugares:
                if p.get("id") in vistos:
                    continue
                vistos.add(p.get("id"))
                resumo["lugares"] += 1
                nome = (p.get("displayName") or {}).get("text", "")
                fora = motivo_fora(p, cidade, excl)
                if fora:
                    resumo["fora"][fora.split(" (")[0]] = resumo["fora"].get(fora.split(" (")[0], 0) + 1
                    print(f"  fora   {nome[:34]:34} {fora}")
                    continue
                ficha = f"{nome} | {p.get('formattedAddress','')} | {p.get('businessStatus','')} | {p.get('primaryType','')} | avaliacoes {p.get('userRatingCount') or 0} (nota {p.get('rating') or '-'}) | {p.get('googleMapsUri','')}"
                lead, como = ja_conhecido(p, cidade, leads)
                if lead:
                    resumo["ja_no_funil"] += 1
                    # so com o mesmo telefone e a mesma unidade; mesmo @ ou nome pode ser outra filial
                    if como == "mesmo telefone" and not lead.get("tem_maps"):
                        sql.evidencia("google_maps", f"{ficha} | achada na busca por termo ({como})"[:900], fonte, lead_id=lead["id"])
                        lead["tem_maps"] = True
                        resumo["maps_registrado_em_conhecido"] += 1
                    print(f"  ja tem {nome[:34]:34} {como}: {lead['nome'][:30]}")
                    continue
                cnpj, como_cnpj = achar_cnpj(p, cidade, receita)
                if cnpj and any(l.get("cnpj") == cnpj for l in leads):
                    resumo["ja_no_funil"] += 1
                    print(f"  ja tem {nome[:34]:34} mesmo CNPJ {cnpj}")
                    continue
                nn, cn = normalizar_texto(nome), normalizar_texto(cidade)
                obs = f"Achada no Google Maps pela busca \"{termo}\". " + (
                    f"CNPJ ligado por {como_cnpj}." if cnpj else
                    (f"CNPJ a verificar ({como_cnpj})." if como_cnpj else "CNPJ a verificar: sem telefone ou endereco igual no recorte da Receita."))
                prox = "Validar CNPJ" if cnpj else "Achar o CNPJ (achada no Google Maps); Analista de redes pode qualificar antes"
                sql.add("insert into leads (nome, nome_normalizado, cidade, cidade_normalizada, uf, status, proxima_acao, cnpj, origem_registro, observacao) "
                        f"select {q(nome)}, {q(nn)}, {q(cidade)}, {q(cn)}, 'SC', 'bruto', {q(prox)}, {q(cnpj)}, "
                        f"{q('google_maps:busca ' + chr(34) + termo + chr(34) + ' (' + hoje + ')')}, {q(obs[:300])} "
                        f"where not exists (select 1 from opt_out o where o.tipo = 'nome_cidade' and o.valor = {q(nn + '|' + cn)}) "
                        "on conflict (nome_normalizado, cidade_normalizada) do nothing")
                ref = f"(select id from leads where nome_normalizado = {q(nn)} and cidade_normalizada = {q(cn)})"
                sql.add(f"insert into evidencias (lead_id, etapa, campo, valor, fonte) select {ref}, 'cacador_maps', 'google_maps', "
                        f"{q((ficha + ' | lead novo da busca por termo')[:900])}, {q(fonte)} where {ref} is not null")
                tipo, valor = classificar_site(p.get("websiteUri"))
                canais = []
                if tipo == "whatsapp":
                    tel, _ = normalizar_telefone(valor)
                    if tel:
                        canais.append(("whatsapp", tel, None, valor))
                elif tipo:
                    canais.append((tipo, valor, None, p.get("websiteUri")))
                tel, tipo_tel = normalizar_telefone(p.get("nationalPhoneNumber") or "")
                if tel:
                    canais.append(("telefone", tel, tipo_tel, p.get("nationalPhoneNumber")))
                for t, v, det, orig in canais:
                    sql.add("insert into canais (lead_id, tipo, valor, valor_original, detalhe, origem, verificado) "
                            f"select {ref}, {q(t)}, {q(v)}, {q(orig)}, {q(det)}, {q('google maps: ficha da loja (' + hoje + ')')}, 'confirmado' "
                            f"where {ref} is not null on conflict (lead_id, tipo, valor) do nothing")
                leads.append({"id": None, "cnpj": cnpj, "nome": nome, "cidade": cidade, "tem_maps": True,
                              "telefones": [p.get("nationalPhoneNumber")] if p.get("nationalPhoneNumber") else [],
                              "instagram": [valor] if tipo == "instagram" else []})
                resumo["novos"] += 1
                resumo["novos_com_cnpj"] += 1 if cnpj else 0
                print(f"  NOVO   {nome[:34]:34} {('CNPJ ' + cnpj) if cnpj else 'sem CNPJ'} {valor if tipo == 'instagram' else ''}")
        if max_buscas is not None and feitas >= max_buscas:
            break
    resumo["buscas_google"] = 0 if respostas_teste is not None else places_api.buscas_nesta_execucao()
    resumo["mensagens_enviadas"] = 0
    sql.execucao(lote_id, resumo, consumo={"google_places": resumo["buscas_google"]})
    sql.salvar(saida)
    print(json.dumps(resumo, ensure_ascii=False))
    return resumo


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 2 or "--cidade" not in a:
        sys.exit(__doc__)
    cidades = [a[i + 1] for i, x in enumerate(a) if x == "--cidade"]
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    mb = opt("--max-buscas")
    main(a[0], a[1], cidades, int(mb) if mb else None, opt("--lote"), opt("--teste"), opt("--feitas"))
