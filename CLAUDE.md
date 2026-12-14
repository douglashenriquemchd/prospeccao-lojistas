# Projeto: Prospeccao de lojistas - annakocksleepwear

## Quem somos
Industria de pijamas (marca annakocksleepwear), Santa Catarina. Vendemos EXCLUSIVAMENTE no atacado, para lojistas, em todo o Brasil.

## Cliente ideal (ICP)
- Lojas multimarcas de pijamas.
- Lojas de lingerie / moda intima / moda praia que tambem vendem pijamas.

## Excluir (nunca abordar)
- Lojas de pijamas com marca propria (ex.: loja que so vende a propria marca, fabricantes, redes de franquia).
- Atacadistas e fabricantes (sao concorrentes).

## Pipeline (um agente por etapa)
1. Cacador: busca lojas por cidade/UF (Google Places, diretorios). Saida: lista bruta.
2. Validador de CNPJ: situacao ativa + CNAE compativel (comercio varejista de roupas, lingerie, moda praia). Fonte: BrasilAPI / base aberta da Receita.
3. Analista de redes: Instagram e site. Vende pijama? Multimarca? Marca propria? Nota de fit 0-10.
4. Cacador de WhatsApp: celular com WhatsApp (telefone do CNPJ, link no Instagram, botao do site).
5. Redator: mensagem personalizada (loja, cidade) + catalogo.
6. Disparador/SDR: envia, registra resposta, follow-up em 2, 5 e 10 dias. Passa para humano quando houver interesse.
7. Maestro: fila de lotes por cidade/regiao, sem duplicados, metricas do funil.

## Status de lead
bruto > validado > qualificado > com_whatsapp > pronto_para_envio > enviado > respondeu > pedido
Tambem: descartado (com motivo).

## Regras de seguranca (obrigatorias)
- NUNCA enviar mensagem sem aprovacao humana do lote. Preparar lotes e parar.
- WhatsApp: usar API oficial (Meta Cloud API ou provedor), com opcao clara de sair. Sem disparo em massa.
- Instagram: poucos perfis por vez, sem automacao agressiva.
- LGPD: registrar a origem de cada dado e respeitar pedidos de remocao.
- Nao inventar dados: se nao confirmou, status "a verificar".
- Gastos (APIs pagas) e conexoes de contas: pedir confirmacao.

## Expansao por ondas
Piloto Florianopolis > Sul > Sudeste > Centro-Oeste > Nordeste e Norte. Mesmo time de agentes, regioes sao lotes de trabalho.
Configuracao por regiao: mensagem/catalogo (clima), frete e prazo, ritmo de envio.

## Metricas
Leads encontrados, validados, qualificados, com WhatsApp, enviados, taxa de resposta, primeiro pedido, ticket medio.
