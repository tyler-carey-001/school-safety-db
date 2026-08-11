-- Archive the pre-1.0.0 scores before the method redesign recomputes them.
--
-- Why a separate table rather than versioned rows in `scores`: that table's
-- PK is (nces_school_id, school_year), so two method versions cannot coexist
-- in it without a rebuild, and the API has no use for score history. 95K rows
-- is nothing on disk, and this is both the rollback source and the diff source
-- for every "which grades changed, and why" verification query.
--
-- The INSERT is guarded by the empty-table check so re-running against a DB
-- that already archived (e.g. a restored backup) can't double the rows.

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

INSERT INTO scores_archive (
    nces_school_id, school_year, serious_per_1k, moderate_per_1k,
    total_incidents, serious_share, safety_score, transparency_grade,
    scoreable, flags, method_version, computed_at
)
SELECT nces_school_id, school_year, serious_per_1k, moderate_per_1k,
       total_incidents, serious_share, safety_score, transparency_grade,
       scoreable, flags, method_version, computed_at
FROM scores
WHERE NOT EXISTS (SELECT 1 FROM scores_archive);
