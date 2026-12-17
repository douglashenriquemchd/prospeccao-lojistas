"""Etapa 2b - Localizador (Google Maps / Places). Fica entre o Validador de CNPJ e o Analista de redes.

Para cada loja validada, faz UMA busca no Google Places ("nome fantasia, endereco, cidade - SC") e:
  - liga o lugar ao CNPJ: telefone igual ou endereco igual (rua + numero) = confirmado;
    so nome parecido na mesma cidade = provavel ("a verificar"); nada disso = nao encontrado.
  - registra site, Instagram, Facebook, link de WhatsApp e telefone do Maps (canais), com a origem.
  - loja confirmada e "fechada permanentemente" no Maps -> descartada, com o motivo.
  - gera a entrada do Analista de redes com o @ ja conhecido (1 consulta a Meta em vez de ate 3).
Nao envia nada a ninguem. Gera SQL para o agente aplicar no Supabase.

Uso:
  python3 pipeline/localizador.py <lojas.json> <saida.sql> <entrada_redes.json> [--lote LOTE] [--receita PASTA]
    lojas.json: [{"cnpj", "nome", "cidade", "bairro", "telefones": [...], "endereco": opcional}]
    --receita: pasta com os est*.csv filtrados da Receita, para completar o endereco pelo CNPJ.
"""
import csv, difflib, glob, json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import normalizar_texto, normalizar_telefone
from sql import Lote
import places_api

GENERICAS = {"moda", "modas", "loja", "lojas", "store", "boutique", "intima", "intimas", "lingerie", "lingeries",
             "praia", "fitness", "e", "de", "da", "do", "das", "dos", "ltda", "me", "epp", "comercio", "artigos",
             "vestuario", "roupas", "acessorios", "pijamas", "pijama", "sleepwear"}
PREDIOS = {"shopping_mall", "supermarket", "grocery_store", "hypermarket", "department_store", "premise", "street_address", "route"}
IG_RESERVADOS = {"p", "reel", "reels", "stories", "explore", "tv", "accounts", "share"}


def _tokens(s):
    return [t for t in normalizar_texto(s).split() if t not in GENERICAS]


def similaridade_nome(a, b):
    ta, tb = " ".join(_tokens(a)), " ".join(_tokens(b))
    if not ta or not tb:
        return 0.0
    if ta in tb or tb in ta:
        return 1.0
    return difflib.SequenceMatcher(None, ta, tb).ratio()


def _ult8(tel):
    d = re.sub(r"\D", "", tel or "")
    return d[-8:] if len(d) >= 8 else None


def endereco_bate(endereco_receita, endereco_maps):
    """Rua (palavra significativa) e numero iguais."""
    if not endereco_receita or not endereco_maps:
        return False
    r, m = normalizar_texto(endereco_receita), normalizar_texto(endereco_maps)
    num = re.findall(r"\b(\d{1,5})\b", r)
    if not num or not re.search(rf"\b{num[0]}\b", m):
        return False
    ruas = [t for t in r.split() if len(t) >= 4 and not t.isdigit() and t not in {"rua", "avenida", "rodovia", "servidao", "travessa", "loja", "sala"}]
    return any(t in m.split() for t in ruas)


def classificar_site(url):
    """-> (tipo do canal, valor normalizado)."""
    if not url:
        return None, None
    u = url.strip()
    m = re.search(r"instagram\.com/([A-Za-z0-9_.]+)", u, re.I)
    if m and m.group(1).lower() not in IG_RESERVADOS:
        return "instagram", "@" + m.group(1).lower().rstrip(".")
    if re.search(r"facebook\.com|fb\.com", u, re.I):
        return "facebook", u.split("?")[0]
    m = re.search(r"(?:wa\.me/|api\.whatsapp\.com/send\?phone=)(\d{10,13})", u, re.I)
    if m:
        return "whatsapp", m.group(1)
    # site de shopping, supermercado ou galeria nao e o site da loja (o Maps poe o do predio)
    if re.search(r"shopping|giassi|angeloni|bistek|fort\.?atacadista|galeria|mall\b", u.split("?")[0], re.I):
        return None, None
    return "site", u.split("?")[0]


def avaliar(loja, lugares):
    """Escolhe o melhor lugar e diz como ele se liga ao CNPJ. Funcao pura (testavel sem internet)."""
    tels = {_ult8(t) for t in loja.get("telefones", []) if _ult8(t)}
    cidade = normalizar_texto(loja.get("cidade", ""))
    melhor = None
    for p in lugares:
        nome = (p.get("displayName") or {}).get("text", "")
        end = p.get("formattedAddress", "")
        # o proprio shopping/supermercado, ou um ponto que e so o endereco (sem tipo), nao e a loja
        if p.get("primaryType") in PREDIOS or not p.get("primaryType") or normalizar_texto(nome) in normalizar_texto(end):
            continue
        sinais = []
        if tels and _ult8(p.get("nationalPhoneNumber") or p.get("internationalPhoneNumber")) in tels:
            sinais.append("telefone igual ao do CNPJ")
        if endereco_bate(loja.get("endereco"), end):
            sinais.append("endereco igual ao do CNPJ")
        sim = similaridade_nome(loja["nome"], nome)
        na_cidade = bool(cidade) and cidade in normalizar_texto(end)
        if sim >= 0.6 and na_cidade:
            sinais.append(f"nome parecido ({sim:.2f}) na mesma cidade")
        forte = any(s.startswith(("telefone", "endereco")) for s in sinais)
        pontos = (2 if forte else 0) + (1 if sinais else 0) + sim
        if sinais and (melhor is None or pontos > melhor["pontos"]):
            melhor = {"lugar": p, "sinais": sinais, "pontos": pontos,
                      "ligacao": "confirmado" if forte else "provavel"}
    return melhor


def enderecos_da_receita(pasta, cnpjs):
    achados = {}
    for f in sorted(glob.glob(str(Path(pasta) / "est*.csv"))):
        with open(f, encoding="utf-8", errors="replace", newline="") as fh:
            for r in csv.reader(fh, delimiter=";"):
                c = r[0] + r[1] + r[2]
                if c in cnpjs:
                    achados[c] = " ".join(x for x in (r[13], r[14], r[15], r[16]) if x).strip()
        if len(achados) == len(cnpjs):
            break
    return achados


def main(entrada, saida_sql, saida_redes, lote_id=None, receita=None):
    lojas = json.load(open(entrada, encoding="utf-8"))
    if receita:
        ends = enderecos_da_receita(receita, {l["cnpj"] for l in lojas if l.get("cnpj") and not l.get("endereco")})
        for l in lojas:
            l.setdefault("endereco", ends.get(l.get("cnpj")))
    sql = Lote("localizador")
    resumo = {"confirmado": 0, "provavel": 0, "nao_encontrado": 0, "fechada": 0, "com_instagram": 0, "nao_buscado": 0}
    para_redes = []
    fonte = "Google Maps (Places API), consultado em " + __import__("datetime").date.today().isoformat()
    for loja in lojas:
        cnpj = loja["cnpj"]
        texto = ", ".join(x for x in (loja["nome"], loja.get("endereco"), loja.get("bairro"), loja.get("cidade")) if x) + " - SC"
        try:
            lugares = places_api.buscar(texto)
        except places_api.LimitePlaces as err:
            print(f"PARADO: {err}. As lojas restantes ficam para a proxima execucao.")
            resumo["nao_buscado"] = len(lojas) - lojas.index(loja)
            break
        m = avaliar(loja, lugares)
        if not m:
            resumo["nao_encontrado"] += 1
            sql.evidencia("google_maps", f"Nao encontrada no Google Maps (busca: {texto})", fonte, cnpj=cnpj)
            sql.atualizar({"observacao": "Google Maps: nao encontrada. Analista de redes tenta o @ pelo nome."}, cnpj=cnpj,
                          so_se_status=["validado"])
            para_redes.append({k: loja.get(k) for k in ("cnpj", "nome", "cidade", "bairro")})
            print(f"{loja['nome'][:32]:32} -> nao encontrada")
            continue
        p, lig = m["lugar"], m["ligacao"]
        verif = "confirmado" if lig == "confirmado" else "a verificar"
        nome_maps = (p.get("displayName") or {}).get("text", "")
        status = p.get("businessStatus", "")
        sql.evidencia("google_maps", f"{nome_maps} | {p.get('formattedAddress','')} | {status} | {p.get('primaryType','')} | "
                      f"ligacao {lig}: {', '.join(m['sinais'])} | avaliacoes {p.get('userRatingCount') or 0} (nota {p.get('rating') or '-'}) | {p.get('googleMapsUri','')}"[:900], fonte, cnpj=cnpj)
        tipo, valor = classificar_site(p.get("websiteUri"))
        handle = None
        if tipo == "whatsapp":
            tel, _ = normalizar_telefone(valor)
            if tel:
                sql.canal("whatsapp", tel, "google maps: link de WhatsApp no campo site", verif, cnpj=cnpj, original=valor)
        elif tipo:
            sql.canal(tipo, valor, "google maps: campo site", verif, cnpj=cnpj, original=p.get("websiteUri"))
            handle = valor.lstrip("@") if tipo == "instagram" else None
        tel, tipo_tel = normalizar_telefone(p.get("nationalPhoneNumber") or "")
        if tel:
            sql.canal("telefone", tel, "google maps: telefone da ficha", verif, cnpj=cnpj, detalhe=tipo_tel,
                      original=p.get("nationalPhoneNumber"))
        if lig == "confirmado" and status == "CLOSED_PERMANENTLY":
            resumo["fechada"] += 1
            sql.atualizar({"status": "descartado", "proxima_acao": None,
                           "motivo_descarte": f"Google Maps: fechada permanentemente ({', '.join(m['sinais'])})"},
                          cnpj=cnpj, so_se_status=["bruto", "validado"])
            print(f"{loja['nome'][:32]:32} -> fechada permanentemente")
            continue
        resumo[lig] += 1
        obs = f"Google Maps: {nome_maps} ({'ligada ao CNPJ' if lig == 'confirmado' else 'A verificar: so nome parecido'})"
        if status == "CLOSED_TEMPORARILY":
            obs = "A verificar: Google Maps diz fechada temporariamente. " + obs
        sql.atualizar({"observacao": obs[:300]}, cnpj=cnpj, so_se_status=["validado"])
        item = {k: loja.get(k) for k in ("cnpj", "nome", "cidade", "bairro")}
        if handle:
            resumo["com_instagram"] += 1
            item["handles"] = [handle]
            item["handle_do_maps"] = lig
        para_redes.append(item)
        print(f"{loja['nome'][:32]:32} -> {lig} {('@' + handle) if handle else tipo or '-'}")
    resumo["buscas_google"] = places_api.buscas_nesta_execucao()
    resumo["mensagens_enviadas"] = 0
    sql.execucao(lote_id, resumo, consumo={"google_places": resumo["buscas_google"]})
    sql.salvar(saida_sql)
    json.dump(para_redes, open(saida_redes, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(resumo, ensure_ascii=False))


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 3:
        sys.exit(__doc__)
    opc = {a[i]: a[i + 1] for i in range(3, len(a) - 1, 2)}
    main(a[0], a[1], a[2], opc.get("--lote"), opc.get("--receita"))
