CREATE TABLE keyboard_equivalents (
    revision text NOT NULL, intent text NOT NULL, locale text NOT NULL,
    screen_path text NOT NULL, key_trace text NOT NULL, terminal_ref text NOT NULL,
    verified_by text NOT NULL,
    PRIMARY KEY (revision,intent,locale),
    FOREIGN KEY (revision,intent,locale) REFERENCES spoken_commands(revision,intent,locale)
);
CREATE TABLE voice_publications (
    revision text PRIMARY KEY REFERENCES voice_revisions(code),
    snapshot jsonb NOT NULL, checksum char(64) NOT NULL, signed_by text NOT NULL,
    signed_at timestamptz NOT NULL DEFAULT now()
);
