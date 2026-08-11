-- Count of member schools flagged `silent_record`, per geo.
--
-- Needed because method 1.0.0 drops rankable districts from ~4,300 to ~2,400:
-- most district pages will have no percentile. A reporting profile ("4 of its
-- 6 schools reported no incidents at all") is a better page than a blank, and
-- it is the site's own thesis stated per-district.

ALTER TABLE geo_rankings ADD COLUMN n_silent INTEGER;
