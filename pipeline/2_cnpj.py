"""Etapa 2 - Validador de CNPJ - ESQUELETO, ainda nao implementada (aguardando decisao de onde rodar e liberacao de rede).

Entrada: leads com status 'bruto' do lote informado.
Saida:   'validado' (CNPJ ativo + CNAE compativel) ou 'descartado' (com motivo)
Regras:  registrar fonte de cada conclusao em 'evidencias'; nao confirmado = 'a verificar';
         respeitar opt_out; parar ao fim do lote e gerar relatorio para revisao humana.
Fontes: site/Instagram (rodape, bio) para descobrir o CNPJ; BrasilAPI para situacao e CNAE.
Digito verificador: comum.cnpj_digitos_validos (offline).
"""
import sys

sys.exit("Etapa 2 - Validador de CNPJ ainda nao implementada. Nada foi executado.")
