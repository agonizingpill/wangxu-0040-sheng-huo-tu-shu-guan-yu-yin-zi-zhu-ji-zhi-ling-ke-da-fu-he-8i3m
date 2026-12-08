CREATE TABLE kiosks (
    code text PRIMARY KEY,
    branch text NOT NULL,
    languages text[] NOT NULL CHECK (cardinality(languages)>0)
);
CREATE TABLE voice_revisions (
    code text PRIMARY KEY, kiosk text NOT NULL REFERENCES kiosks(code),
    version_label text NOT NULL, prepared_by text NOT NULL,
    stage text NOT NULL DEFAULT 'draft' CHECK (stage IN ('draft','published')),
    UNIQUE(kiosk,version_label)
);
CREATE TABLE spoken_commands (
    revision text REFERENCES voice_revisions(code), intent text NOT NULL, locale text NOT NULL,
    spoken_text text NOT NULL, mandatory boolean NOT NULL,
    PRIMARY KEY(revision,intent,locale)
);
