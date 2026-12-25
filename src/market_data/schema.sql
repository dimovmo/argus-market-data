CREATE SCHEMA IF NOT EXISTS market_data;

CREATE SEQUENCE IF NOT EXISTS market_data.instrument_id_seq
    START 1;

CREATE TABLE IF NOT EXISTS market_data.instruments (
    id INTEGER PRIMARY KEY
        DEFAULT nextval('market_data.instrument_id_seq'),

    provider VARCHAR NOT NULL,
    exchange VARCHAR,
    symbol VARCHAR NOT NULL,
    provider_instrument_id VARCHAR NOT NULL,

    asset_class VARCHAR NOT NULL,
    instrument_type VARCHAR NOT NULL,

    base_currency VARCHAR,
    quote_currency VARCHAR,

    timezone VARCHAR,
    volume_type VARCHAR,

    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    UNIQUE (provider, provider_instrument_id)
);

CREATE TABLE IF NOT EXISTS market_data.candles (
    instrument_id INTEGER NOT NULL,
    timeframe VARCHAR NOT NULL,

    open_time TIMESTAMPTZ NOT NULL,
    close_time TIMESTAMPTZ NOT NULL,

    open DOUBLE NOT NULL,
    high DOUBLE NOT NULL,
    low DOUBLE NOT NULL,
    close DOUBLE NOT NULL,
    volume DOUBLE,

    available_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (instrument_id, timeframe, open_time),

    FOREIGN KEY (instrument_id)
        REFERENCES market_data.instruments(id),

    CHECK (close_time > open_time),
    CHECK (available_at >= close_time),

    CHECK (high >= low),
    CHECK (high >= open),
    CHECK (high >= close),
    CHECK (low <= open),
    CHECK (low <= close),

    CHECK (volume >= 0)
);