-- Peer-comparison inputs behind the 1.0.0 transparency grade.
--
-- Stored per row rather than recomputed at render time because three separate
-- consumers need the same numbers: the school page ("schools this size
-- typically report about 12 incidents; this one reported 0"), the district
-- page's reporting profile, and any future rescore that needs to diff against
-- this one. Recomputing in each would be three chances to disagree.

ALTER TABLE scores ADD COLUMN peer_reference_rate REAL;
ALTER TABLE scores ADD COLUMN expected_incidents  REAL;
ALTER TABLE scores ADD COLUMN reported_ratio      REAL;
ALTER TABLE scores ADD COLUMN categories_reported INTEGER;
ALTER TABLE scores ADD COLUMN peer_cohort         TEXT;
