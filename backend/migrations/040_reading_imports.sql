-- Resumable bulk reading imports: jobs may be picked up ('processing') and requeued.
DO $$
DECLARE
    cname text;
BEGIN
    SELECT conname INTO cname
    FROM pg_constraint
    WHERE conrelid = 'jobs'::regclass
      AND contype = 'c'
      AND pg_get_constraintdef(oid) ILIKE '%queued%'
      AND pg_get_constraintdef(oid) ILIKE '%succeeded%'
      AND pg_get_constraintdef(oid) ILIKE '%failed%';
    IF cname IS NOT NULL THEN
        EXECUTE format('ALTER TABLE jobs DROP CONSTRAINT %I', cname);
    END IF;
END $$;
ALTER TABLE jobs ADD CONSTRAINT jobs_status_check
    CHECK (status IN ('queued', 'processing', 'succeeded', 'failed'));
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS lease_owner text;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS leased_at timestamptz;

CREATE TABLE reading_imports (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    revision text NOT NULL REFERENCES voice_revisions(code),
    expected integer NOT NULL CHECK (expected > 0),
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'processing', 'completed', 'failed')),
    result jsonb,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE TABLE reading_import_items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    import_id bigint NOT NULL REFERENCES reading_imports(id) ON DELETE CASCADE,
    item_index integer NOT NULL,
    ref text NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'recorded', 'rejected')),
    detail text,
    recorded_ref text,
    UNIQUE (import_id, item_index),
    UNIQUE (import_id, ref)
);
CREATE INDEX reading_items_pending ON reading_import_items(import_id, id)
    WHERE status = 'pending';
CREATE INDEX reading_items_status ON reading_import_items(import_id, status);
