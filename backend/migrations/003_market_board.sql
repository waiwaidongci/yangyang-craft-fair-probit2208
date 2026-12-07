-- Two-session co-training: approved board versions, single-version selection and
-- standby call sheets. Raw stall ledgers remain in their own venue datasets.

CREATE TABLE market_splits (
    code text PRIMARY KEY CHECK (char_length(code) BETWEEN 2 AND 48 AND code ~ '^[A-Za-z0-9._-]+$'),
    label text NOT NULL CHECK (char_length(label) BETWEEN 2 AND 120),
    created_by uuid REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE board_versions (
    id uuid PRIMARY KEY,
    split_code text NOT NULL REFERENCES market_splits(code),
    run_id uuid NOT NULL REFERENCES runs(id),
    scope text NOT NULL CHECK (scope IN ('east_only','west_only','co_trained_pool')),
    status text NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate','selected','superseded')),
    selection_reason text,
    selected_by uuid REFERENCES users(id),
    selected_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    -- A run can only be registered once per split; only one version drives calls.
    UNIQUE (split_code, run_id),
    UNIQUE (split_code) INCLUDE (status) WHERE status = 'selected'
);

CREATE TABLE standby_calls (
    id uuid PRIMARY KEY,
    split_code text NOT NULL REFERENCES market_splits(code),
    stall_id text NOT NULL,
    venue text NOT NULL CHECK (venue IN ('east','west')),
    position integer NOT NULL CHECK (position >= 1),
    call_round integer NOT NULL CHECK (call_round >= 1),
    status text NOT NULL DEFAULT 'called' CHECK (status IN ('called','retained')),
    board_version_id uuid NOT NULL REFERENCES board_versions(id),
    standby_probability double precision NOT NULL,
    training_scope text NOT NULL,
    called_by uuid REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    -- An already-called stall keeps its slot and is never issued twice within a split.
    UNIQUE (split_code, stall_id),
    UNIQUE (split_code, position)
);

CREATE INDEX board_versions_split ON board_versions (split_code, created_at DESC, id DESC);
CREATE INDEX standby_calls_roster ON standby_calls (split_code, position);
