# Pipeline de prospeccao - annakocksleepwear

## Banco oficial: Supabase
- Projeto `prospeccao-lojistas` (regiao sa-east-1, Sao Paulo), plano gratuito.
- Esquema: `db/migrations/001_schema_inicial.sql` (Postgres). RLS ligado sem politicas:
  a chave publica nao le nada; acesso so pelo painel ou por agentes com chave de servico.
- Historico de status automatico (gatilho). Para registrar a etapa: `set local pipeline.etapa = '<etapa>'`.
- Visao `funil_por_lote` com as metricas do funil.
- O SQLite local (`db/leads.db`) foi a primeira versao e serve so para testes offline.

Regras do projeto: ver `CLAUDE.md`. Somente biblioteca padrao do Python 3.

| Etapa | Script | Situacao |
|---|---|---|
| 1 Coleta | `pipeline/1_coleta.py <csv>` | pronta (offline) |
| 2 CNPJ | `pipeline/2_cnpj.py` | esqueleto |
| 3 Redes | `pipeline/3_redes.py` | esqueleto |
| 4 WhatsApp | `pipeline/4_whatsapp.py` | esqueleto |
| Maestro | `pipeline/maestro.py --saida relatorios/x.md` | pronto (somente leitura) |

Etapas 5 e 6 (redator e disparador) estao fora desta fase. Nenhuma mensagem e enviada.

Mapeamento de status da coleta:
- `a verificar (prioridade)` / `a verificar` -> `bruto` (prioridade marcada)
- `descartar (a confirmar)` -> `bruto` com `suspeita_descarte` preenchida
- `descartado` -> `descartado` com motivo

Lotes: `piloto-florianopolis`; demais cidades de SC em `sc-outras-cidades`.
Pedidos de remocao (LGPD): inserir na tabela `opt_out`; bloqueiam importacao e etapas.

## Agentes (um por etapa)

| Etapa | Agente (.claude/agents) | Script | Usa internet |
|---|---|---|---|
| 0 | atualizador-base | pipeline/0_atualizar_base.py | Receita (dados abertos) |
| 1 | cacador | pipeline/1_cacador.py | nao |
| 2 | validador-cnpj | pipeline/2_cnpj.py | BrasilAPI |
| 3 | analista-redes | pipeline/redes_coletar.py + 3_redes.py | API oficial do Instagram (via meta_api.py) |
| 4 | cacador-whatsapp | pipeline/4_whatsapp.py | nao |
| 5 | redator | pipeline/5_redator.py | nao |
| 6 | disparador | pipeline/6_disparador.py | nao (so simula; sem codigo de envio) |
| 7 | maestro | pipeline/maestro.py | nao |
| 8 | analista-concorrentes | pipeline/concorrentes_receita.py + concorrentes_instagram.py | Receita + Instagram |

Fluxo de dados: script gera `.sql` -> agente aplica no Supabase -> `execucoes` registra o resumo.
Modelos de mensagem: `config/mensagens/padrao.json`. Base da Receita: `config/receita.json`.
