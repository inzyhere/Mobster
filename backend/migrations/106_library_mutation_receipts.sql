-- Durable explicit library mutations use an account-scoped idempotency receipt.
-- Payloads are never stored; only their canonical SHA-256 and small response metadata.
CREATE TABLE mobster_library_mutation_receipt (
    account_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    mutation_id UUID NOT NULL,
    request_sha256 BYTEA NOT NULL CHECK (octet_length(request_sha256) = 32),
    result JSONB NOT NULL CHECK (jsonb_typeof(result) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (account_id, mutation_id)
);
CREATE INDEX mobster_library_receipt_account_age_idx
    ON mobster_library_mutation_receipt(account_id, created_at);
CREATE INDEX mobster_library_receipt_expiry_idx
    ON mobster_library_mutation_receipt(created_at);
