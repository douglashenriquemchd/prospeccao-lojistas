"""Testes sem internet das regras sensiveis. Rodar: python3 tests/test_regras.py"""
import importlib.util, sys
from pathlib import Path
P = Path(__file__).resolve().parent.parent / "pipeline"
sys.path.insert(0, str(P))
spec = importlib.util.spec_from_file_location("respostas", P / "6_respostas.py")
resp = importlib.util.module_from_spec(spec); spec.loader.exec_module(resp)
import localizador as L

OPT_OUT = {
    "SAIR": True, "Sair": True, "Por favor, me tire da lista": True, "remova meu número": True,
    "Não tenho interesse": True, "Não entre mais em contato": True, "Não quero mais receber": True,
    "Pare": True, "Isso é spam": True, "Stop": True, "Cancelar": True,
    "Quero sim! Me manda o catálogo": False, "Qual o pedido mínimo?": False, "Parece interessante": False,
    "Tenho interesse": False, "Vou pensar": False, "Oi, quem é?": False, "Me tira uma dúvida: qual o mínimo?": False,
}


def test_opt_out():
    erros = [t for t, e in OPT_OUT.items() if resp.e_opt_out(t) != e]
    assert not erros, erros


def test_localizador():
    loja = {"nome": "Verona Moda Intima", "cidade": "Sao Jose", "telefones": ["+554899998358"],
            "endereco": "RUA SALVADOR DE MATTOS 315 SALA 2"}
    por_tel = [{"displayName": {"text": "Verona Lingerie"}, "formattedAddress": "São José - SC",
                "nationalPhoneNumber": "(48) 99999-8358", "primaryType": "clothing_store"}]
    assert L.avaliar(loja, por_tel)["ligacao"] == "confirmado"
    por_end = [{"displayName": {"text": "Outro nome"}, "formattedAddress": "R. Salvador de Mattos, 315 - São José - SC", "primaryType": "clothing_store"}]
    assert L.avaliar(loja, por_end)["ligacao"] == "confirmado"
    so_nome = [{"displayName": {"text": "Verona Moda Íntima"}, "formattedAddress": "Av X, 10, São José - SC", "primaryType": "clothing_store"}]
    assert L.avaliar(loja, so_nome)["ligacao"] == "provavel"
    assert L.avaliar(loja, [{"displayName": {"text": "Verona Pizzaria"}, "formattedAddress": "Florianópolis - SC", "primaryType": "restaurant"}]) is None
    # ponto sem tipo (so o endereco do predio) nao e a loja
    assert L.avaliar(loja, [{"displayName": {"text": "Verona Lingerie"}, "formattedAddress": "São José - SC", "nationalPhoneNumber": "(48) 99999-8358"}]) is None
    assert L.classificar_site("https://www.instagram.com/veronalingerie/") == ("instagram", "@veronalingerie")
    assert L.classificar_site("https://instagram.com/p/abc")[0] == "site"
    assert L.classificar_site("https://wa.me/5548999990000") == ("whatsapp", "5548999990000")
    assert not L.endereco_bate("RUA JOAO 12", "R. João, 120 - Centro")


if __name__ == "__main__":
    test_opt_out(); test_localizador(); print("ok: opt-out e localizador")
