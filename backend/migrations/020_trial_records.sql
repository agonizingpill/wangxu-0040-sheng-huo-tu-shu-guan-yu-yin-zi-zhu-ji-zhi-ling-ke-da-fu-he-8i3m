CREATE TABLE training_trials (
    ref text PRIMARY KEY, locale text NOT NULL,
    words_per_min real NOT NULL CHECK(words_per_min BETWEEN 60 AND 260),
    noise_db real NOT NULL CHECK(noise_db BETWEEN 15 AND 80),
    onset_ms real NOT NULL CHECK(onset_ms BETWEEN 0 AND 1500),
    repeat_prompt boolean NOT NULL, understood boolean NOT NULL
);
CREATE TABLE kiosk_trials (
    ref text PRIMARY KEY, revision text NOT NULL, intent text NOT NULL, locale text NOT NULL,
    reader text NOT NULL, provenance text NOT NULL CHECK(provenance IN ('onsite','synthetic')),
    words_per_min real NOT NULL CHECK(words_per_min BETWEEN 60 AND 260),
    noise_db real NOT NULL CHECK(noise_db BETWEEN 15 AND 80),
    onset_ms real NOT NULL CHECK(onset_ms BETWEEN 0 AND 1500),
    repeat_prompt boolean NOT NULL, understood boolean NOT NULL,
    FOREIGN KEY(revision,intent,locale) REFERENCES spoken_commands(revision,intent,locale)
);
CREATE TABLE trial_assessments (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, trial text NOT NULL REFERENCES kiosk_trials(ref),
    result jsonb NOT NULL
);
