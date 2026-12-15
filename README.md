# Pipeline de prospeccao - annakocksleepwear

## Banco oficial: Supabase
- Projeto `prospeccao-lojistas` (regiao sa-east-1, Sao Paulo), plano gratuito.
- Esquema: `db/migrations/` (001 inicial, 003 mensagens, 004 estado dos agentes, 005 consumo) (Postgres). RLS ligado sem politicas:
  a chave publica nao le nada; acesso so pelo painel ou por agentes com chave de servico.
- Historico de status automatico (gatilho). Para registrar a etapa: `set local pipeline.etapa = '<etapa>'`.
- Visoes: `funil_por_lote` (funil), `resultados_por_lote` (resultado e consumo de cada lote),
  `consumo_mensal` (uso de cada recurso no mes, cota gratuita e custo estimado; precos em `precos_recursos`).

Regras do projeto: ver `CLAUDE.md`. Somente biblioteca padrao do Python 3.

Ordem de um lote: Cacador (Receita) -> Validador CNPJ -> Localizador (Google Maps) -> Analista de redes
-> Cacador de WhatsApp -> Redator -> APROVACAO HUMANA -> Disparador. Nenhuma mensagem e enviada sem aprovacao.

Mapeamento de status da coleta:
- `a verificar (prioridade)` / `a verificar` -> `bruto` (prioridade marcada)
- `descartar (a confirmar)` -> `bruto` com `suspeita_descarte` preenchida
- `descartado` -> `descartado` com motivo

Lotes: `piloto-florianopolis`, `sc-outras-cidades`, `florianopolis-receita-01` e `-02`, `grande-florianopolis-01` (Sao Jose, Palhoca, Biguacu).
Pedidos de remocao (LGPD): inserir na tabela `opt_out`; bloqueiam importacao e etapas.

## Agentes (um por etapa)

| Etapa | Agente (.claude/agents) | Script | Usa internet |
|---|---|---|---|
| 0 | atualizador-base | pipeline/0_atualizar_base.py | Receita (dados abertos) |
| 1 | cacador | pipeline/1_cacador.py | nao |
| 2 | validador-cnpj | pipeline/2_cnpj.py | BrasilAPI |
| 2b | localizador | pipeline/localizador.py | Google Places (via places_api.py, so cota gratuita; desligado sem chave) |
| 3 | analista-redes | pipeline/redes_coletar.py + 3_redes.py | API oficial do Instagram (via meta_api.py) |
| 4 | cacador-whatsapp | pipeline/4_whatsapp.py | nao |
| 5 | redator | pipeline/5_redator.py | nao |
| 6 | disparador | pipeline/6_disparador.py | nao (so simula; sem codigo de envio) |
| 6 | disparador (respostas) | pipeline/6_respostas.py | nao (gera SQL: opt-out e passagem para humano) |
| 7 | maestro | pipeline/maestro.py | nao |
| 8 | analista-concorrentes | pipeline/concorrentes_receita.py + concorrentes_instagram.py | Receita + Instagram |

Fluxo de dados: script gera `.sql` -> agente aplica no Supabase -> `execucoes` registra o resumo e `consumo`
registra o uso de cada recurso (consultas a Meta, BrasilAPI, buscas no Google).

APIs externas so por portas unicas com orcamento proprio: `pipeline/meta_api.py` (Instagram) e
`pipeline/places_api.py` (Google Maps). Situacao: `python3 pipeline/meta_api.py` e `python3 pipeline/places_api.py`.

Testes sem internet (opt-out e Localizador): `python3 tests/test_regras.py`.
Cruzar leads sem CNPJ com a Receita: `pipeline/receita_cruzar.py` (le um JSON exportado do Supabase; o SQLite antigo foi aposentado).
Modelos de mensagem: `config/mensagens/padrao.json`. Base da Receita: `config/receita.json`.
