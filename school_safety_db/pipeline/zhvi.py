"""Zillow ZHVI (home value) ingestion — feeds the affordable-safe cross-ref.

Unlike CCD/CRDC, this source has a stable, directly-scriptable download URL
(no manual browser step). Verified live: ~93MB, one row per US city, wide
time-series format (one column per month since 2000-01).
"""

import re

import pandas as pd
import requests

ZHVI_CITY_URL = (
    "https://files.zillowstatic.com/research/public_csvs/zhvi/"
    "City_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"
)

_MONTH_COL_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def download_zhvi(out_path: str, url: str = ZHVI_CITY_URL) -> str:
    """Download the ZHVI CSV in chunks (no auth, no API key needed)."""
    with requests.get(url, stream=True, timeout=120) as resp:
        resp.raise_for_status()
        with open(out_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 1024):
                f.write(chunk)
    return out_path


def normalize_city(name) -> str | None:
    """UPPER(TRIM(name)) — must match the normalization rankings.py applies
    to schools.city, since this is the join key on both sides."""
    if name is None or (isinstance(name, float) and pd.isna(name)):
        return None
    return str(name).strip().upper()


def _latest_month_column(columns: list[str]) -> str:
    month_cols = [c for c in columns if _MONTH_COL_RE.match(c)]
    if not month_cols:
        raise ValueError("No YYYY-MM-DD month columns found in ZHVI CSV header")
    return max(month_cols)  # lexicographic max == chronological max for this format


def load_zhvi_csv(path: str) -> dict:
    """Parse the wide ZHVI CSV -> one row per city with its latest value.

    Rows with a blank/unparseable latest-month value are dropped and counted
    (log-don't-fail, same pattern as loader.py's orphan handling) rather than
    causing the whole load to fail.
    """
    df = pd.read_csv(
        path,
        dtype={
            "RegionID": "Int64",
            "RegionName": str,
            "State": str,
            "Metro": str,
            "CountyName": str,
            "SizeRank": "Int64",
        },
        low_memory=False,
    )
    latest_col = _latest_month_column(df.columns.tolist())
    zhvi = pd.to_numeric(df[latest_col], errors="coerce")

    rows = []
    skipped_blank_value = 0
    for i, value in zhvi.items():
        if pd.isna(value):
            skipped_blank_value += 1
            continue
        r = df.loc[i]
        rows.append(
            {
                "region_id": int(r["RegionID"]),
                "city_raw": r["RegionName"],
                "city_norm": normalize_city(r["RegionName"]),
                "state": r["State"],
                "metro": r["Metro"] if pd.notna(r["Metro"]) else None,
                "county_name": r["CountyName"] if pd.notna(r["CountyName"]) else None,
                "size_rank": int(r["SizeRank"]) if pd.notna(r["SizeRank"]) else None,
                "zhvi_latest": float(value),
                "zhvi_month": latest_col,
            }
        )
    return {"rows": rows, "skipped_blank_value": skipped_blank_value}


def upsert_home_values(conn, rows: list[dict]) -> int:
    conn.executemany(
        """
        INSERT INTO home_values_zhvi (
            region_id, city_raw, city_norm, state, metro, county_name,
            size_rank, zhvi_latest, zhvi_month
        ) VALUES (
            :region_id, :city_raw, :city_norm, :state, :metro, :county_name,
            :size_rank, :zhvi_latest, :zhvi_month
        )
        ON CONFLICT(region_id) DO UPDATE SET
            city_raw=excluded.city_raw, city_norm=excluded.city_norm,
            state=excluded.state, metro=excluded.metro,
            county_name=excluded.county_name, size_rank=excluded.size_rank,
            zhvi_latest=excluded.zhvi_latest, zhvi_month=excluded.zhvi_month,
            loaded_at=CURRENT_TIMESTAMP
        """,
        rows,
    )
    conn.commit()
    return len(rows)
