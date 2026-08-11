-- ============================================================
-- School Safety Database — Common Incident Schema (v0.1, SQLite)
-- Adapted from <prototype-files>/schema.sql (Postgres).
-- Everything joins on nces_school_id (12-char string:
-- 7-char LEAID + 5-char school ID, i.e. CRDC "COMBOKEY").
--
-- Changes from the Postgres original (deliberately narrow):
--   BIGSERIAL PRIMARY KEY      -> INTEGER PRIMARY KEY AUTOINCREMENT
--   DOUBLE PRECISION           -> REAL
--   TIMESTAMPTZ DEFAULT now()  -> TEXT DEFAULT CURRENT_TIMESTAMP
--   flags TEXT[]               -> flags TEXT (comma-joined; matches
--                                  what process_crdc.py already produces)
--   BOOLEAN                    -> left as-is; SQLite stores it fine
--   CREATE TABLE ...           -> CREATE TABLE IF NOT EXISTS ... (idempotent init)
--
-- Design goals (unchanged from the original):
--   1. One normalized incident table that every source
--      (CRDC, FL SESIR, NY VADIR, TX TEA, ...) maps into.
--   2. Severity is assigned by US in the taxonomy table,
--      never trusted from the source.
--   3. Raw source values are preserved for auditability.
-- ============================================================

PRAGMA foreign_keys = ON;

-- ---------- Schema migrations ----------
-- init_db() runs this whole file with CREATE TABLE IF NOT EXISTS on every
-- service start, which means it can create a *missing* table but will never
-- ALTER an existing one. Any column added to a table below is therefore
-- invisible to an already-deployed database. Numbered migrations in
-- sql/migrations/ close that gap; see school_safety_db/migrations.py.
-- Version 0 = "the schema in this file as of the initial deploy".
CREATE TABLE IF NOT EXISTS schema_version (
    version     INTEGER PRIMARY KEY,
    name        TEXT,
    applied_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ---------- Reference: schools (spine from NCES CCD) ----------
CREATE TABLE IF NOT EXISTS schools (
    nces_school_id   CHAR(12) PRIMARY KEY,
    nces_lea_id      CHAR(7)  NOT NULL,
    name             TEXT     NOT NULL,
    district_name    TEXT,
    state            CHAR(2)  NOT NULL,
    city             TEXT,
    address          TEXT,
    zip              VARCHAR(10),
    latitude         REAL,
    longitude        REAL,
    grade_low        VARCHAR(4),          -- 'PK','KG','01'...'12'
    grade_high       VARCHAR(4),
    school_type      TEXT,                -- regular / alternative / special ed / juvenile justice
    is_charter       BOOLEAN,
    is_magnet        BOOLEAN
);
CREATE INDEX IF NOT EXISTS idx_schools_state ON schools(state);
CREATE INDEX IF NOT EXISTS idx_schools_lea   ON schools(nces_lea_id);

-- Enrollment varies by year; keep it separate for per-1,000 rates.
CREATE TABLE IF NOT EXISTS school_years (
    nces_school_id   CHAR(12) REFERENCES schools,
    school_year      CHAR(7)  NOT NULL,    -- '2021-22'
    enrollment       INTEGER,
    PRIMARY KEY (nces_school_id, school_year)
);

-- ---------- Sources ----------
CREATE TABLE IF NOT EXISTS sources (
    source_id        TEXT PRIMARY KEY,     -- 'CRDC', 'FL_SESIR', 'NY_VADIR', 'TX_TEA', ...
    description      TEXT,
    cadence          TEXT,                 -- 'biennial', 'annual'
    url              TEXT
);

-- ---------- Incident taxonomy (OUR canonical categories) ----------
-- severity_tier drives all scoring:
--   3 = serious/violent  (hard to hide; weighted heavily)
--   2 = moderate         (fights w/o weapon, threats, theft)
--   1 = minor/conduct    (used mostly as denominator/context)
--   0 = process/action   (suspensions, expulsions — outcomes, not events)
CREATE TABLE IF NOT EXISTS incident_categories (
    category_code    TEXT PRIMARY KEY,
    label            TEXT NOT NULL,
    severity_tier    SMALLINT NOT NULL CHECK (severity_tier BETWEEN 0 AND 3),
    hard_to_hide     BOOLEAN NOT NULL DEFAULT 0  -- involves police/third parties
);

INSERT OR IGNORE INTO incident_categories VALUES
    ('HOMICIDE',        'Homicide',                                3, 1),
    ('SEX_ASSAULT',     'Rape / sexual assault',                   3, 1),
    ('ROBBERY_WEAPON',  'Robbery with weapon',                     3, 1),
    ('ATTACK_WEAPON',   'Physical attack with weapon',             3, 1),
    ('THREAT_WEAPON',   'Threat of attack with weapon',            3, 1),
    ('FIREARM_POSSESS', 'Firearm or explosive possession',         3, 1),
    ('ARREST',          'School-related arrest',                   3, 1),
    ('LE_REFERRAL',     'Referral to law enforcement',             3, 1),
    ('ATTACK_NOWEAPON', 'Physical attack without weapon',          2, 0),
    ('THREAT_NOWEAPON', 'Threat of attack without weapon',         2, 0),
    ('ROBBERY_NOWEAPON','Robbery without weapon',                  2, 0),
    ('SEX_HARASSMENT',  'Sexual harassment',                       2, 0),
    ('HATE_BIAS',       'Harassment on basis of race/sex/disab.',  2, 0),
    ('DRUGS_ALCOHOL',   'Drug or alcohol incident',                2, 0),
    ('BULLYING',        'Bullying / harassment (general)',         1, 0),
    ('THEFT_MINOR',     'Theft / vandalism (minor)',               1, 0),
    ('DISRUPTION',      'Disruption / other conduct',              1, 0),
    ('OSS',             'Out-of-school suspension (action)',       0, 0),
    ('ISS',             'In-school suspension (action)',           0, 0),
    ('EXPULSION',       'Expulsion (action)',                      0, 0),
    ('CORPORAL',        'Corporal punishment (action)',            0, 0);

-- ---------- The normalized fact table ----------
-- One row = one (school, year, category, source) count.
CREATE TABLE IF NOT EXISTS incidents (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    nces_school_id   CHAR(12) NOT NULL REFERENCES schools,
    school_year      CHAR(7)  NOT NULL,
    source_id        TEXT     NOT NULL REFERENCES sources,
    category_code    TEXT     NOT NULL REFERENCES incident_categories,
    count            INTEGER,             -- NULL = missing/not reported
    count_status     TEXT NOT NULL DEFAULT 'reported'
                     CHECK (count_status IN
                       ('reported',       -- a real number, incl. real zeros
                        'suppressed',     -- masked for privacy (small n)
                        'missing',        -- school skipped the item
                        'not_collected')),-- source doesn't collect this
    source_field     TEXT,                -- original column/variable name (audit trail)
    source_value_raw TEXT,                -- original value before cleaning (audit trail)
    UNIQUE (nces_school_id, school_year, source_id, category_code)
);
CREATE INDEX IF NOT EXISTS idx_incidents_school_year ON incidents(nces_school_id, school_year);

-- ---------- Crosswalk: state/local IDs -> NCES ----------
-- The genuinely hard part. Persist every match + how it was made.
CREATE TABLE IF NOT EXISTS id_crosswalk (
    source_id        TEXT REFERENCES sources,
    source_school_id TEXT NOT NULL,       -- e.g. FL MSID, TX campus number
    source_name_raw  TEXT,
    nces_school_id   CHAR(12) REFERENCES schools,
    match_method     TEXT CHECK (match_method IN
                       ('exact_id','exact_name','fuzzy','manual')),
    match_confidence REAL,                -- 0..1 (fuzzy score)
    reviewed         BOOLEAN DEFAULT 0,
    PRIMARY KEY (source_id, source_school_id)
);

-- ---------- Computed scores (batch job output; the site reads this) ----------
CREATE TABLE IF NOT EXISTS scores (
    nces_school_id     CHAR(12) REFERENCES schools,
    school_year        CHAR(7),
    -- inputs
    serious_per_1k     REAL,   -- tier-3 incidents per 1,000 students (shrunk)
    moderate_per_1k    REAL,
    total_incidents    INTEGER,
    serious_share      REAL,   -- tier>=3 / all tier>=1 incidents ("severity mix")
    -- outputs
    safety_score       REAL,     -- 0-100, severity-weighted, peer-normalized
    transparency_grade CHAR(1),  -- 'A'..'F'; all six reachable as of method 1.0.0
    scoreable          BOOLEAN,  -- 0 => display "insufficient data", never a score
    flags              TEXT,     -- comma-joined, e.g. 'silent_record,low_enrollment_shrunk'
    method_version     TEXT,     -- reproduce any historical score
    -- Peer-comparison inputs behind the transparency grade (method >= 1.0.0).
    -- Stored rather than recomputed at render time so the school page, the
    -- district page and any future rescore all quote the same numbers.
    peer_reference_rate REAL,    -- 25th-pct incidents/1k among reporting peers of this size+level
    expected_incidents  REAL,    -- peer_reference_rate * enrollment / 1000
    reported_ratio      REAL,    -- reported rate / peer_reference_rate; <0.25 => under-reporting
    categories_reported INTEGER, -- non-NULL count among the 14 tier-1..3 categories
    peer_cohort         TEXT,    -- human-readable cohort label, e.g. 'high|~1200'
    computed_at        TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (nces_school_id, school_year)
);

-- Pre-1.0.0 scores, kept for the grade-change diff and as the rollback source.
-- Deliberately not a versioned row in `scores`: its PK is
-- (nces_school_id, school_year), so two method versions cannot coexist there.
CREATE TABLE IF NOT EXISTS scores_archive (
    nces_school_id     CHAR(12),
    school_year        CHAR(7),
    serious_per_1k     REAL,
    moderate_per_1k    REAL,
    total_incidents    INTEGER,
    serious_share      REAL,
    safety_score       REAL,
    transparency_grade CHAR(1),
    scoreable          BOOLEAN,
    flags              TEXT,
    method_version     TEXT,
    computed_at        TEXT,
    archived_at        TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ---------- Zillow ZHVI home values (Phase-3: affordable-safe cross-ref) ----------
CREATE TABLE IF NOT EXISTS home_values_zhvi (
    region_id      INTEGER PRIMARY KEY,   -- Zillow's own stable RegionID
    city_raw       TEXT NOT NULL,         -- Zillow's RegionName, original casing
    city_norm      TEXT NOT NULL,         -- UPPER(TRIM(city_raw)) — join key
    state          CHAR(2) NOT NULL,
    metro          TEXT,
    county_name    TEXT,
    size_rank      INTEGER,
    zhvi_latest    REAL,
    zhvi_month     TEXT,                  -- 'YYYY-MM-DD', latest column in the source CSV
    loaded_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_home_values_state_city ON home_values_zhvi(state, city_norm);

-- ---------- Geo rankings (Phase-3: district/city/state safety leaderboards) ----------
-- One table with a `level` discriminator rather than three tables — mirrors
-- the incidents/scores fact-table pattern, and a future 4th level (e.g.
-- metro) is just another allowed `level` value, not new schema.
CREATE TABLE IF NOT EXISTS geo_rankings (
    level                    TEXT NOT NULL CHECK (level IN ('state','district','city')),
    school_year              CHAR(7) NOT NULL,
    state                    CHAR(2) NOT NULL,
    geo_key                  TEXT NOT NULL,   -- '' for state; nces_lea_id for district; UPPER(TRIM(city)) for city
    display_name             TEXT NOT NULL,   -- postal code / district_name / most-common raw city casing
    n_schools                INTEGER NOT NULL,
    n_scoreable              INTEGER NOT NULL,
    avg_serious_per_1k       REAL,            -- AVG of the RAW rate — never AVG(safety_score); see rankings.py
    percentile_rank          REAL,            -- 0-100 within this (level, school_year) pool; higher = safer
    rankable                 BOOLEAN NOT NULL,-- n_scoreable >= MIN_RANKABLE_SCOREABLE
    zhvi_latest              REAL,            -- city level only; NULL for state/district and unmatched cities
    zhvi_month               TEXT,
    affordability_percentile REAL,            -- city level only; higher = cheaper; see rankings.py inversion note
    n_silent                 INTEGER,         -- members flagged silent_record; lets an unrankable
                                              -- geo show a reporting profile instead of a blank
    method_version           TEXT NOT NULL,
    computed_at              TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (level, school_year, state, geo_key)
);
CREATE INDEX IF NOT EXISTS idx_geo_rankings_lookup
    ON geo_rankings(level, school_year, rankable, percentile_rank);

-- ============================================================
-- Scraper contract: every scrapers/{state}.py must emit rows of
--   (source_school_id, source_name_raw, school_year,
--    category_code, count, count_status, source_field, source_value_raw)
-- Loader resolves NCES IDs via id_crosswalk, then upserts incidents.
-- ============================================================
