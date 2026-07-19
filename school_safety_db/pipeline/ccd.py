"""NCES Common Core of Data (CCD) ingestion — the "spine" table.

CRDC incident data (crdc_process.py) joins against `schools`/`school_years`
via nces_school_id, so this must be loaded *before* CRDC data.

CCD ships as separate per-year files (Directory, School, Student Membership)
from https://nces.ed.gov/ccd/files.asp — that page is a dynamic query tool
with no stable direct-download URL (confirmed while building this), so — like
CRDC — getting the raw files onto disk is a manual browser step, not a
scriptable one. `download_ccd_instructions()` prints where to go; the actual
parsing below expects the files already sitting in a local directory.

IMPORTANT — verify columns before trusting output, same caveat class as
crdc_process.py: CCD variable names are fairly stable across recent years but
NOT guaranteed identical release to release. Run a new year's file through
`inspect_columns()` first and reconcile DIRECTORY_COLUMN_MAP /
MEMBERSHIP_COLUMN_MAP against the actual header row before loading for real.
"""

import glob
import os
import sys

import pandas as pd

# Column name candidates, in priority order — first match wins. These names
# are the well-established CCD variable names as of recent releases, but
# MUST be checked against the actual downloaded file header (inspect_columns)
# before a new year's data is trusted.
DIRECTORY_COLUMN_MAP = {
    "nces_school_id": ["NCESSCH", "SCHID_NCES"],
    "nces_lea_id": ["LEAID"],
    "name": ["SCH_NAME"],
    "district_name": ["LEA_NAME"],
    "state": ["ST", "LSTATE"],
    "city": ["LCITY"],
    "address": ["LSTREET1"],
    "zip": ["LZIP"],
    "latitude": ["LATCOD", "LAT"],
    "longitude": ["LONCOD", "LON"],
    "grade_low": ["GSLO"],
    "grade_high": ["GSHI"],
    "school_type": ["SCH_TYPE_TEXT", "SCH_TYPE"],
    "is_charter": ["CHARTER_TEXT", "CHARTR_TEXT"],
    "is_magnet": ["MAGNET_TEXT"],
}

MEMBERSHIP_COLUMN_MAP = {
    "nces_school_id": ["NCESSCH", "SCHID_NCES"],
    "enrollment": ["MEMBER", "TOTAL_INDICATOR", "STUDENT_COUNT"],
}


def download_ccd_instructions(year: str) -> str:
    return (
        f"NCES CCD has no stable direct-download URL — the files.asp portal is a "
        f"dynamic query tool. Manually download for school year {year}:\n"
        f"  1. Go to https://nces.ed.gov/ccd/files.asp\n"
        f"  2. Select 'Nonfiscal', 'School' level, school year {year}\n"
        f"  3. Download the 'Directory' file AND the 'Membership' (enrollment) file\n"
        f"  4. Unzip both into data/raw/ccd/{year}/\n"
        f"  5. Run: school-safety-db load-ccd --dir data/raw/ccd/{year} "
        f"--school-year {year}\n"
    )


def _find_csv(data_dir: str, keyword: str) -> str | None:
    matches = [
        p
        for p in glob.glob(os.path.join(data_dir, "*.csv"))
        if keyword.lower() in os.path.basename(p).lower()
    ]
    return matches[0] if matches else None


def _pick_column(df: pd.DataFrame, candidates: list[str]) -> str | None:
    upper_cols = {c.upper(): c for c in df.columns}
    for cand in candidates:
        if cand in upper_cols:
            return upper_cols[cand]
    return None


def inspect_columns(path: str) -> None:
    """Print the header row of a CCD CSV — run this before trusting a new year's load."""
    df = pd.read_csv(path, dtype=str, nrows=0, encoding_errors="replace")
    print(f"{os.path.basename(path)}: {len(df.columns)} columns")
    for c in df.columns:
        print(f"  {c}")


def load_directory_csv(path: str) -> list[dict]:
    df = pd.read_csv(path, dtype=str, low_memory=False, encoding_errors="replace")
    df.columns = [c.strip() for c in df.columns]

    # latitude/longitude/is_magnet are genuinely absent from the Directory
    # component (confirmed against the real 2021-22 file header — they live
    # in a separate geocode file NCES doesn't publish a stable link for) —
    # map view is out of V1 scope, so these are expected gaps, not warnings.
    optional_fields = ("is_charter", "is_magnet", "latitude", "longitude")
    resolved = {}
    for field, candidates in DIRECTORY_COLUMN_MAP.items():
        col = _pick_column(df, candidates)
        if col is None and field not in optional_fields:
            print(f"  ! directory column not found for '{field}' — check header vs DIRECTORY_COLUMN_MAP")
        resolved[field] = col

    rows = []
    for _, r in df.iterrows():
        nces_id = r.get(resolved["nces_school_id"])
        if not isinstance(nces_id, str) or not nces_id.strip():
            continue
        rows.append(
            {
                "nces_school_id": nces_id.strip().zfill(12),
                "nces_lea_id": str(r.get(resolved["nces_lea_id"], "") or "").strip().zfill(7),
                "name": r.get(resolved["name"]),
                "district_name": r.get(resolved["district_name"]),
                "state": r.get(resolved["state"]),
                "city": r.get(resolved["city"]),
                "address": r.get(resolved["address"]),
                "zip": r.get(resolved["zip"]),
                "latitude": _to_float(r.get(resolved["latitude"])) if resolved["latitude"] else None,
                "longitude": _to_float(r.get(resolved["longitude"])) if resolved["longitude"] else None,
                "grade_low": r.get(resolved["grade_low"]),
                "grade_high": r.get(resolved["grade_high"]),
                "school_type": r.get(resolved["school_type"]),
                "is_charter": _to_bool(r.get(resolved["is_charter"])) if resolved["is_charter"] else None,
                "is_magnet": _to_bool(r.get(resolved["is_magnet"])) if resolved["is_magnet"] else None,
            }
        )
    return rows


def load_membership_csv(path: str, school_year: str) -> list[dict]:
    df = pd.read_csv(path, dtype=str, low_memory=False, encoding_errors="replace")
    df.columns = [c.strip() for c in df.columns]

    id_col = _pick_column(df, MEMBERSHIP_COLUMN_MAP["nces_school_id"])
    enr_col = _pick_column(df, MEMBERSHIP_COLUMN_MAP["enrollment"])
    if id_col is None or enr_col is None:
        sys.exit(
            "membership file missing expected columns — run inspect_columns() "
            "and reconcile MEMBERSHIP_COLUMN_MAP"
        )

    enr = pd.to_numeric(df[enr_col], errors="coerce")
    out = pd.DataFrame(
        {
            "nces_school_id": df[id_col].str.strip().str.zfill(12),
            "school_year": school_year,
            "enrollment": enr,
        }
    )
    # CCD membership files are often one row per school/grade/subgroup —
    # sum to a single per-school total for the target year.
    out = out.groupby(["nces_school_id", "school_year"], as_index=False)["enrollment"].sum(min_count=1)
    return out.to_dict("records")


def _to_float(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _to_bool(v) -> bool | None:
    if v is None:
        return None
    v = str(v).strip().lower()
    if v in ("yes", "y", "1", "true"):
        return True
    if v in ("no", "n", "0", "false"):
        return False
    return None


def upsert_schools(conn, rows: list[dict]) -> int:
    conn.executemany(
        """
        INSERT INTO schools (
            nces_school_id, nces_lea_id, name, district_name, state, city,
            address, zip, latitude, longitude, grade_low, grade_high,
            school_type, is_charter, is_magnet
        ) VALUES (
            :nces_school_id, :nces_lea_id, :name, :district_name, :state, :city,
            :address, :zip, :latitude, :longitude, :grade_low, :grade_high,
            :school_type, :is_charter, :is_magnet
        )
        ON CONFLICT(nces_school_id) DO UPDATE SET
            nces_lea_id=excluded.nces_lea_id, name=excluded.name,
            district_name=excluded.district_name, state=excluded.state,
            city=excluded.city, address=excluded.address, zip=excluded.zip,
            latitude=excluded.latitude, longitude=excluded.longitude,
            grade_low=excluded.grade_low, grade_high=excluded.grade_high,
            school_type=excluded.school_type, is_charter=excluded.is_charter,
            is_magnet=excluded.is_magnet
        """,
        rows,
    )
    conn.commit()
    return len(rows)


def upsert_school_years(conn, rows: list[dict]) -> int:
    conn.executemany(
        """
        INSERT INTO school_years (nces_school_id, school_year, enrollment)
        VALUES (:nces_school_id, :school_year, :enrollment)
        ON CONFLICT(nces_school_id, school_year) DO UPDATE SET
            enrollment=excluded.enrollment
        """,
        rows,
    )
    conn.commit()
    return len(rows)
