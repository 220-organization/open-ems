-- Ubetter Open API tenants managed from /admin (password encrypted at app layer).
-- Plants: named groups of sources shown as one entry in the Power Flow picker.

CREATE TABLE IF NOT EXISTS ubetter_account (
    id BIGSERIAL PRIMARY KEY,
    key VARCHAR(64) NOT NULL,
    username VARCHAR(128) NOT NULL,
    tenant_username VARCHAR(128) NOT NULL,
    password_enc TEXT NOT NULL,
    base_url VARCHAR(512),
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_ubetter_account_key UNIQUE (key)
);

CREATE TABLE IF NOT EXISTS plant (
    id BIGSERIAL PRIMARY KEY,
    name VARCHAR(200) NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS plant_member (
    id BIGSERIAL PRIMARY KEY,
    plant_id BIGINT NOT NULL REFERENCES plant (id) ON DELETE CASCADE,
    provider VARCHAR(16) NOT NULL,
    source_id VARCHAR(128) NOT NULL,
    label VARCHAR(200) NOT NULL DEFAULT '',
    capacity_kwh DOUBLE PRECISION,
    CONSTRAINT uq_plant_member_source UNIQUE (plant_id, provider, source_id),
    CONSTRAINT ck_plant_member_provider CHECK (
        provider IN ('deye', 'huawei', 'ubetter', 'gridlab')
    )
);

CREATE INDEX IF NOT EXISTS idx_plant_member_plant_id ON plant_member (plant_id);
CREATE INDEX IF NOT EXISTS idx_plant_enabled_sort ON plant (enabled, sort_order, id);
