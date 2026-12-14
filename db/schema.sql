-- Banco de leads - prospeccao de lojistas (annakocksleepwear)
-- Regra geral: nada entra sem origem. Dado nao confirmado = 'a verificar'.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS lotes (
    id            TEXT PRIMARY KEY,              -- ex.: piloto-florianopolis
    descricao     TEXT NOT NULL,
    regiao        TEXT,
    onda          TEXT,                          -- piloto, sul, sudeste...
    criado_em     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS leads (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    nome                TEXT NOT NULL,
    nome_normalizado    TEXT NOT NULL,
    cidade              TEXT NOT NULL,
    cidade_normalizada  TEXT NOT NULL,
    uf                  TEXT,
    bairro              TEXT,
    lote_id             TEXT REFERENCES lotes(id),
    tipo_declarado      TEXT,                    -- como veio na coleta
    status              TEXT NOT NULL DEFAULT 'bruto' CHECK (status IN (
                          'bruto','validado','qualificado','com_whatsapp',
                          'pronto_para_envio','enviado','respondeu','pedido','descartado')),
    motivo_descarte     TEXT,
    prioridade          INTEGER NOT NULL DEFAULT 0,   -- 1 = prioridade na coleta
    suspeita_descarte   TEXT,                    -- motivo a confirmar antes de descartar
    observacao          TEXT,
    proxima_acao        TEXT,
    -- etapa 2: CNPJ
    cnpj                TEXT,
    cnpj_status         TEXT NOT NULL DEFAULT 'a verificar',  -- a verificar | valido | invalido | nao_encontrado
    cnpj_situacao       TEXT,                    -- ATIVA, BAIXADA...
    cnae_principal      TEXT,
    cnae_compativel     INTEGER,                 -- 1/0/NULL
    -- etapa 3: redes
    vende_pijama        TEXT NOT NULL DEFAULT 'a verificar',  -- sim | provavel | nao | a verificar
    multimarca          TEXT NOT NULL DEFAULT 'a verificar',
    marca_propria       TEXT NOT NULL DEFAULT 'a verificar',
    nota_fit            INTEGER CHECK (nota_fit BETWEEN 0 AND 10),
    -- etapa 4: WhatsApp
    whatsapp_status     TEXT NOT NULL DEFAULT 'a verificar',  -- confirmado | provavel | sem_whatsapp | a verificar
    -- controle
    origem_registro     TEXT NOT NULL,           -- arquivo/fonte de onde o lead veio
    criado_em           TEXT NOT NULL DEFAULT (datetime('now')),
    atualizado_em       TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (nome_normalizado, cidade_normalizada)
);

-- Cada canal de contato com origem (LGPD)
CREATE TABLE IF NOT EXISTS canais (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id       INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    tipo          TEXT NOT NULL CHECK (tipo IN ('telefone','whatsapp','site','instagram','facebook','email')),
    valor         TEXT NOT NULL,                 -- normalizado (E.164, URL, @handle)
    valor_original TEXT,
    detalhe       TEXT,                          -- ex.: celular / fixo
    origem        TEXT NOT NULL,                 -- de onde veio o dado
    verificado    TEXT NOT NULL DEFAULT 'a verificar',
    coletado_em   TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (lead_id, tipo, valor)
);

-- Cada conclusao de cada etapa, com fonte
CREATE TABLE IF NOT EXISTS evidencias (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id       INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    etapa         TEXT NOT NULL,                 -- coleta | cnpj | redes | whatsapp
    campo         TEXT NOT NULL,
    valor         TEXT,
    fonte         TEXT NOT NULL,                 -- URL ou base
    registrado_em TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS historico_status (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id       INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    de_status     TEXT,
    para_status   TEXT NOT NULL,
    etapa         TEXT NOT NULL,
    motivo        TEXT,
    registrado_em TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Pedidos de remocao (LGPD). Bloqueiam importacao e todas as etapas.
CREATE TABLE IF NOT EXISTS opt_out (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo          TEXT NOT NULL CHECK (tipo IN ('telefone','cnpj','nome_cidade','instagram','email')),
    valor         TEXT NOT NULL,
    motivo        TEXT,
    registrado_em TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (tipo, valor)
);

-- Execucoes de cada etapa (para auditoria e para o maestro)
CREATE TABLE IF NOT EXISTS execucoes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    etapa         TEXT NOT NULL,
    lote_id       TEXT,
    resumo        TEXT,
    executado_em  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
CREATE INDEX IF NOT EXISTS idx_leads_lote   ON leads(lote_id);
CREATE INDEX IF NOT EXISTS idx_canais_valor ON canais(tipo, valor);
