"""Load crdc_process.py's CSV outputs into SQLite.

Not present in the original prototype — process_crdc.py only wrote CSVs to
disk. This is the missing piece that gets that output into the schools/
incidents/scores tables the web API reads from.
"""

import sqlite3

import pandas as pd


def _known_school_ids(conn: sqlite3.Connection) -> set:
    return {r[0] for r in conn.execute("SELECT nces_school_id FROM schools")}


def load_incidents(conn: sqlite3.Connection, incidents_csv: str, source_id: str = "CRDC") -> dict:
    """Upsert incidents_normalized.csv rows into `incidents`.

    Skips rows whose nces_school_id isn't in `schools` (closed schools, or ID
    drift between the CCD and CRDC collection years — expected, not a bug)
    and returns counts so the caller can decide whether the skip rate looks
    sane.
    """
    df = pd.read_csv(incidents_csv, dtype={"nces_school_id": str})
    df["nces_school_id"] = df["nces_school_id"].str.zfill(12)

    known = _known_school_ids(conn)
    orphans = df[~df["nces_school_id"].isin(known)]
    df = df[df["nces_school_id"].isin(known)]

    # This source's crosswalk is trivial (CRDC's COMBOKEY *is* the NCES ID),
    # kept only for audit-trail consistency with the scraper contract in
    # schema.sqlite.sql — real fuzzy matching is for a future state scraper
    # whose native IDs genuinely differ from nces_school_id.
    crosswalk_rows = [
        (source_id, nces_id, None, nces_id, "exact_id", 1.0, 1)
        for nces_id in df["nces_school_id"].unique()
    ]
    conn.executemany(
        """
        INSERT OR IGNORE INTO id_crosswalk
            (source_id, source_school_id, source_name_raw, nces_school_id,
             match_method, match_confidence, reviewed)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        crosswalk_rows,
    )

    rows = df.where(pd.notna(df), None).to_dict("records")
    conn.executemany(
        """
        INSERT INTO incidents (
            nces_school_id, school_year, source_id, category_code,
            count, count_status, source_field, source_value_raw
        ) VALUES (
            :nces_school_id, :school_year, :source_id, :category_code,
            :count, :count_status, :source_field, NULL
        )
        ON CONFLICT(nces_school_id, school_year, source_id, category_code)
        DO UPDATE SET
            count=excluded.count,
            count_status=excluded.count_status,
            source_field=excluded.source_field
        """,
        rows,
    )
    conn.commit()

    return {
        "loaded": len(rows),
        "skipped_orphans": len(orphans),
        "orphan_ids": sorted(orphans["nces_school_id"].unique().tolist())[:20],
    }


def load_scores(conn: sqlite3.Connection, scores_csv: str) -> dict:
    df = pd.read_csv(scores_csv, dtype={"nces_school_id": str})
    df["nces_school_id"] = df["nces_school_id"].str.zfill(12)

    known = _known_school_ids(conn)
    orphans = df[~df["nces_school_id"].isin(known)]
    df = df[df["nces_school_id"].isin(known)].copy()

    df["scoreable"] = df["scoreable"].astype(bool).astype(int)
    df["flags"] = df["flags"].fillna("")
    # scores.csv carries n_serious/n_moderate/n_minor (not a single total) —
    # total_incidents is their sum, NULL only if every module was missing.
    incident_cols = [c for c in ("n_serious", "n_moderate", "n_minor") if c in df.columns]
    df["total_incidents"] = df[incident_cols].sum(axis=1, min_count=1) if incident_cols else None

    rows = df.where(pd.notna(df), None).to_dict("records")
    conn.executemany(
        """
        INSERT INTO scores (
            nces_school_id, school_year, serious_per_1k, moderate_per_1k,
            total_incidents, serious_share, safety_score, transparency_grade,
            scoreable, flags, method_version
        ) VALUES (
            :nces_school_id, :school_year, :serious_per_1k, :moderate_per_1k,
            :total_incidents, :serious_share, :safety_score, :transparency_grade,
            :scoreable, :flags, :method_version
        )
        ON CONFLICT(nces_school_id, school_year) DO UPDATE SET
            serious_per_1k=excluded.serious_per_1k,
            moderate_per_1k=excluded.moderate_per_1k,
            total_incidents=excluded.total_incidents,
            serious_share=excluded.serious_share,
            safety_score=excluded.safety_score,
            transparency_grade=excluded.transparency_grade,
            scoreable=excluded.scoreable,
            flags=excluded.flags,
            method_version=excluded.method_version,
            computed_at=CURRENT_TIMESTAMP
        """,
        rows,
    )

    # CRDC collects its own enrollment figure (used for serious_per_1k etc).
    # When CCD's membership file wasn't available to populate school_years
    # directly (see cli.py load-ccd), backfill from CRDC's own count instead
    # — but only where school_years has no value yet, so a real CCD
    # membership load (more authoritative) is never clobbered by this.
    if "enrollment" in df.columns:
        year_rows = df[["nces_school_id", "school_year", "enrollment"]].dropna(subset=["enrollment"])
        conn.executemany(
            """
            INSERT INTO school_years (nces_school_id, school_year, enrollment)
            VALUES (:nces_school_id, :school_year, :enrollment)
            ON CONFLICT(nces_school_id, school_year) DO UPDATE SET
                enrollment = COALESCE(school_years.enrollment, excluded.enrollment)
            """,
            year_rows.to_dict("records"),
        )

    conn.commit()

    return {
        "loaded": len(rows),
        "skipped_orphans": len(orphans),
        "orphan_ids": sorted(orphans["nces_school_id"].unique().tolist())[:20],
    }
