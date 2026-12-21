CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    category TEXT NOT NULL CHECK (length(trim(category)) BETWEEN 1 AND 60),
    amount_kopecks INTEGER NOT NULL CHECK (amount_kopecks BETWEEN 1 AND 999999999999),
    period TEXT NOT NULL CHECK (period IN ('month', 'year')),
    first_charge_date TEXT NOT NULL CHECK (date(first_charge_date, '+0 days') IS first_charge_date),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    is_deleted INTEGER NOT NULL DEFAULT 0 CHECK (is_deleted IN (0, 1) AND (is_deleted = 0 OR is_active = 0)),
    resumed_on TEXT CHECK (resumed_on IS NULL OR date(resumed_on, '+0 days') IS resumed_on),
    creation_key TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE IF NOT EXISTS payments (
    -- Повторное использование ID после паузы опасно для открытых в браузере форм.
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscription_id INTEGER NOT NULL REFERENCES subscriptions(id) ON DELETE RESTRICT,
    planned_date TEXT NOT NULL CHECK (date(planned_date, '+0 days') IS planned_date),
    amount_kopecks INTEGER NOT NULL CHECK (amount_kopecks BETWEEN 1 AND 999999999999),
    paid_date TEXT CHECK (paid_date IS NULL OR date(paid_date, '+0 days') IS paid_date),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'paid', 'skipped')),
    CHECK ((status = 'paid') = (paid_date IS NOT NULL)),
    UNIQUE (subscription_id, planned_date)
) STRICT;

CREATE INDEX IF NOT EXISTS by_plan ON payments(planned_date);
CREATE INDEX IF NOT EXISTS by_status ON payments(status, planned_date);
CREATE INDEX IF NOT EXISTS by_fact ON payments(paid_date) WHERE status = 'paid';
