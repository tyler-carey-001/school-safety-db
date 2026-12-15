"""Batch-compute state/district/city safety leaderboards + the ZHVI
affordability cross-reference. Run after load-incidents (needs `scores`
populated) and after load-zhvi (for the city-level affordability join,
optional — city/district/state rankings still work without it, just with
zhvi_latest/affordability_percentile left NULL).

Two correctness rules enforced throughout this module, found the hard way
while planning this feature — do not reintroduce either:

1. `scores.safety_score` is a NATIONAL PERCENTILE RANK (see crdc_process.py
   ~line 315), not a raw rate. Averaging it across a district/city is
   statistically meaningless (percentile ranks aren't additive). Every
   aggregate here is built from the RAW `serious_per_1k` rate — never
   `AVG(safety_score)` — then a FRESH percentile is computed within this
   level's own pool via `_rank_safety`, mirroring crdc_process.py's own
   `100 * (1 - w.rank(pct=True))` formula.
2. Affordability must be inverted the same way: plain `zhvi_latest.rank(pct=True)`
   gives the HIGHEST percentile to the MOST EXPENSIVE city (rank ascending on
   raw price), which is backwards for a field meant to read "higher = more
   affordable." Use `100 * (1 - zhvi_latest.rank(pct=True))` here too.
"""

import numpy as np
import pandas as pd

MIN_RANKABLE_SCOREABLE = 5  # see sql/schema.sqlite.sql comment + docs/ARCHITECTURE.md sparsity notes
METHOD_VERSION = "rankings-0.1.0"


def _load_scored_schools(conn, school_year: str) -> pd.DataFrame:
    rows = conn.execute(
        """
        SELECT s.nces_school_id, s.nces_lea_id, s.district_name, s.state, s.city,
               sc.serious_per_1k, sc.scoreable
        FROM scores sc
        JOIN schools s ON s.nces_school_id = sc.nces_school_id
        WHERE sc.school_year = ?
        """,
        (school_year,),
    ).fetchall()
    return pd.DataFrame([dict(r) for r in rows])


def _mode_or_first(series: pd.Series):
    m = series.mode()
    return m.iloc[0] if not m.empty else series.iloc[0]


def _rank_safety(avg_rate: pd.Series) -> pd.Series:
    """Higher = safer. NaN in -> NaN out (pandas .rank() skips NaN)."""
    return 100 * (1 - avg_rate.rank(pct=True))


def _aggregate(df: pd.DataFrame, group_cols: list[str], display_col: str, min_scoreable: int) -> pd.DataFrame:
    """Shared aggregation used by all three levels: n_schools, n_scoreable,
    avg_serious_per_1k (scoreable-only), display_name (mode of display_col).
    """
    scoreable = df[df["scoreable"] == 1]

    n_schools = df.groupby(group_cols).size().rename("n_schools")
    n_scoreable = scoreable.groupby(group_cols).size().rename("n_scoreable")
    avg_rate = scoreable.groupby(group_cols)["serious_per_1k"].mean().rename("avg_serious_per_1k")
    display_name = df.groupby(group_cols)[display_col].agg(_mode_or_first).rename("display_name")

    out = pd.concat([n_schools, n_scoreable, avg_rate, display_name], axis=1).reset_index()
    out["n_scoreable"] = out["n_scoreable"].fillna(0).astype(int)
    out["rankable"] = out["n_scoreable"] >= min_scoreable

    out["percentile_rank"] = np.nan
    mask = out["rankable"]
    out.loc[mask, "percentile_rank"] = _rank_safety(out.loc[mask, "avg_serious_per_1k"])

    # zhvi_*/affordability_percentile are city-level-only columns, but every
    # level is upserted through the same geo_rankings columns (see
    # upsert_geo_rankings), so state/district rows need these present as
    # NULL rather than missing entirely. compute_city_rankings overwrites
    # them with real values afterward.
    out["zhvi_latest"] = np.nan
    out["zhvi_month"] = None
    out["affordability_percentile"] = np.nan
    return out


def compute_state_rankings(
    df: pd.DataFrame, school_year: str, min_scoreable: int = MIN_RANKABLE_SCOREABLE
) -> pd.DataFrame:
    out = _aggregate(df, ["state"], "state", min_scoreable)
    out["level"] = "state"
    out["geo_key"] = ""
    out["display_name"] = out["state"]
    out["school_year"] = school_year
    return out


def compute_district_rankings(
    df: pd.DataFrame, school_year: str, min_scoreable: int = MIN_RANKABLE_SCOREABLE
) -> pd.DataFrame:
    out = _aggregate(df, ["state", "nces_lea_id"], "district_name", min_scoreable)
    out["level"] = "district"
    out["geo_key"] = out["nces_lea_id"]
    out["school_year"] = school_year
    return out.drop(columns=["nces_lea_id"])


def compute_city_rankings(
    df: pd.DataFrame,
    school_year: str,
    zhvi_df: pd.DataFrame | None,
    min_scoreable: int = MIN_RANKABLE_SCOREABLE,
) -> pd.DataFrame:
    df = df.copy()
    df["city_norm"] = df["city"].fillna("").str.strip().str.upper()
    # Schools with no recorded city can't be meaningfully grouped — drop them
    # rather than lumping them into a bogus "" city per state.
    df = df[df["city_norm"] != ""]
    out = _aggregate(df, ["state", "city_norm"], "city", min_scoreable)
    out["level"] = "city"
    out["geo_key"] = out["city_norm"]
    out["school_year"] = school_year
    out = out.drop(columns=["city_norm"])

    # _aggregate() already added zhvi_latest/zhvi_month as NULL placeholders
    # (shared shape across all levels) — drop them before merging in the
    # real per-city values, else pandas suffixes both sides _x/_y instead of
    # producing a plain "zhvi_latest" column.
    out = out.drop(columns=["zhvi_latest", "zhvi_month"])
    if zhvi_df is not None and not zhvi_df.empty:
        z = zhvi_df[["state", "city_norm", "zhvi_latest", "zhvi_month"]].copy()
        # geo_key for city level IS city_norm — join on (state, geo_key) == (state, city_norm).
        out = out.merge(z, left_on=["state", "geo_key"], right_on=["state", "city_norm"], how="left").drop(
            columns=["city_norm"]
        )
    else:
        out["zhvi_latest"] = np.nan
        out["zhvi_month"] = None

    # Affordability percentile computed over ALL cities with a ZHVI match
    # (not gated by `rankable`) — matches the blog framing "cheapest 25%
    # of matched cities nationally," a comparison among priced cities,
    # not among cities that happen to have enough scored schools.
    out["affordability_percentile"] = np.nan
    zmask = out["zhvi_latest"].notna()
    out.loc[zmask, "affordability_percentile"] = 100 * (1 - out.loc[zmask, "zhvi_latest"].rank(pct=True))

    return out


def compute_all_rankings(conn, school_year: str, min_scoreable: int = MIN_RANKABLE_SCOREABLE) -> dict:
    df = _load_scored_schools(conn, school_year)
    if df.empty:
        raise ValueError(f"No scores found for school_year={school_year!r} — run load-incidents first")

    zhvi_rows = conn.execute(
        "SELECT state, city_norm, zhvi_latest, zhvi_month, size_rank FROM home_values_zhvi "
        "WHERE zhvi_latest IS NOT NULL"
    ).fetchall()
    zhvi_df = pd.DataFrame([dict(r) for r in zhvi_rows]) if zhvi_rows else None
    if zhvi_df is not None:
        # Guard against (rare) distinct Zillow regions normalizing to the same
        # (state, city) string, which would otherwise fan out the join below —
        # keep the most prominent entry (lowest SizeRank = largest city).
        zhvi_df = zhvi_df.sort_values("size_rank").drop_duplicates(
            subset=["state", "city_norm"], keep="first"
        )

    state_df = compute_state_rankings(df, school_year, min_scoreable)
    district_df = compute_district_rankings(df, school_year, min_scoreable)
    city_df = compute_city_rankings(df, school_year, zhvi_df, min_scoreable)

    result = {}
    for level, level_df in (("state", state_df), ("district", district_df), ("city", city_df)):
        level_df["method_version"] = METHOD_VERSION
        n = upsert_geo_rankings(conn, level, school_year, level_df)
        result[level] = {"rows": n, "rankable": int(level_df["rankable"].sum())}

    # Match rate is scoped to rankable cities specifically — that's the pool
    # the affordable-safe feature actually draws from. (An earlier version
    # divided "all cities with a zhvi match" by "rankable cities," two
    # different populations, which could exceed 100%.)
    total_rankable_cities = int(city_df["rankable"].sum())
    matched_among_rankable = int((city_df["rankable"] & city_df["zhvi_latest"].notna()).sum())
    result["zhvi_match"] = {
        "matched": matched_among_rankable,
        "total_rankable_cities": total_rankable_cities,
        "match_rate": (100 * matched_among_rankable / total_rankable_cities)
        if total_rankable_cities
        else 0.0,
    }
    return result


def upsert_geo_rankings(conn, level: str, school_year: str, df: pd.DataFrame) -> int:
    """Whole level is always recomputed together as one batch, so a plain
    delete-then-insert is simpler and safer here than a per-row upsert."""
    conn.execute("DELETE FROM geo_rankings WHERE level = ? AND school_year = ?", (level, school_year))

    cols = [
        "level",
        "school_year",
        "state",
        "geo_key",
        "display_name",
        "n_schools",
        "n_scoreable",
        "avg_serious_per_1k",
        "percentile_rank",
        "rankable",
        "zhvi_latest",
        "zhvi_month",
        "affordability_percentile",
        "method_version",
    ]
    records = df[cols].where(pd.notna(df[cols]), None).to_dict("records")
    for r in records:
        r["rankable"] = int(bool(r["rankable"]))

    conn.executemany(
        """
        INSERT INTO geo_rankings (
            level, school_year, state, geo_key, display_name,
            n_schools, n_scoreable, avg_serious_per_1k, percentile_rank,
            rankable, zhvi_latest, zhvi_month, affordability_percentile,
            method_version
        ) VALUES (
            :level, :school_year, :state, :geo_key, :display_name,
            :n_schools, :n_scoreable, :avg_serious_per_1k, :percentile_rank,
            :rankable, :zhvi_latest, :zhvi_month, :affordability_percentile,
            :method_version
        )
        """,
        records,
    )
    conn.commit()
    return len(records)
