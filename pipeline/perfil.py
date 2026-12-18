"""Perfil da empresa (cliente ideal): o unico lugar com palavras e atividades do produto.

Os agentes nao tem palavra de produto no codigo: leem daqui.
Empresa ativa: variavel EMPRESA (slug, padrao "anna-kock") -> config/empresas/<slug>/perfil.json.
Ajustes feitos no escritorio (tela Perfil da empresa): variavel PERFIL_AJUSTES com o caminho de um JSON
{"perfil.receita.cnaes_alvo": [...], "icp.palavras_chave_nome.forte.termos": [...], ...}, exportado pelo
Maestro com `select perfil_ajustes_json(1)`. Valem por cima do arquivo.

Uso no codigo:
    import perfil
    P = perfil.atual()                    # o perfil.json da empresa
    icp = perfil.carregar("icp")           # arquivo apontado em perfil["arquivos"]["icp"]
    rx = perfil.regex("regex_produto")     # regex compilada de perfil["textos"]

Linha de comando:
    python3 pipeline/perfil.py                 # mostra o perfil ativo
    python3 pipeline/perfil.py --sql saida.sql # SQL que grava a versao atual no banco (tabela perfis_icp),
                                               # so se mudou desde a ultima (compara o hash)
"""
import copy
import hashlib
import json
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def slug():
    return os.environ.get("EMPRESA", "anna-kock")


@lru_cache(maxsize=None)
def ajustes():
    """Ajustes do escritorio (caminho com pontos -> valor). Vazio se PERFIL_AJUSTES nao estiver definida."""
    p = os.environ.get("PERFIL_AJUSTES")
    if not p or not Path(p).exists():
        return {}
    d = json.loads(Path(p).read_text(encoding="utf-8") or "{}")
    return d if isinstance(d, dict) else {}


def _aplicar(doc, raiz):
    doc = copy.deepcopy(doc)
    for cam, valor in sorted(ajustes().items()):
        partes = cam.split(".")
        if partes[0] != raiz or len(partes) < 2:
            continue
        alvo = doc
        for k in partes[1:-1]:
            alvo = alvo.setdefault(k, {})
        alvo[partes[-1]] = valor
    return doc


@lru_cache(maxsize=None)
def _arquivo(empresa=None):
    caminho = RAIZ / "config/empresas" / (empresa or slug()) / "perfil.json"
    return json.loads(caminho.read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def atual(empresa=None):
    return _aplicar(_arquivo(empresa), "perfil")


def caminho(nome, empresa=None):
    """Caminho de um arquivo da empresa (icp, concorrentes, marcas_terceiros, mensagens, regioes, marca)."""
    return RAIZ / _arquivo(empresa)["arquivos"][nome]


@lru_cache(maxsize=None)
def _carregar_arquivo(nome, empresa=None):
    return json.loads(caminho(nome, empresa).read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def carregar(nome, empresa=None):
    return _aplicar(_carregar_arquivo(nome, empresa), nome)


def regex(chave, empresa=None, secao="textos"):
    return re.compile(atual(empresa)[secao][chave], re.I)


def lista(chave, empresa=None, secao="textos"):
    return list(atual(empresa)[secao][chave])


def todas():
    """Slugs de todas as empresas configuradas."""
    return sorted(p.parent.name for p in (RAIZ / "config/empresas").glob("*/perfil.json"))


def documento(empresa=None):
    """O que esta nos ARQUIVOS da empresa (sem os ajustes do escritorio, que ficam em perfil_ajustes)."""
    p = _arquivo(empresa)
    doc = {"perfil": p}
    for nome in ("icp", "concorrentes", "marcas_terceiros", "mensagens"):
        try:
            doc[nome] = _carregar_arquivo(nome, empresa)
        except (KeyError, FileNotFoundError):
            pass
    return doc


def _q(s):
    return "'" + str(s).replace("'", "''") + "'"


def sql_versao(empresa=None):
    doc = documento(empresa)
    texto = json.dumps(doc, ensure_ascii=False, sort_keys=True)
    h = hashlib.sha256(texto.encode()).hexdigest()[:16]
    e = doc["perfil"]["empresa"]
    return (f"select registrar_perfil({int(e['id'])}, {_q(e['slug'])}, {_q(e['nome'])}, {_q(texto)}::jsonb, {_q(h)}, "
            f"'arquivo config/empresas/{e['slug']}/perfil.json') as versao;\n")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--sql":
        Path(sys.argv[2]).write_text(sql_versao(), encoding="utf-8")
        print("SQL em", sys.argv[2])
    else:
        print(json.dumps(atual(), ensure_ascii=False, indent=2))
