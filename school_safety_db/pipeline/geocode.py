"""Backfill schools.latitude/longitude from NCES's public school geocode
service. The CCD Directory file we load schools from (see ccd.py) doesn't
include coordinates — this is a separate NCES/EDGE dataset entirely, but it
joins cleanly on nces_school_id.

Unlike CCD/CRDC's dynamic-portal downloads, this is a live, paginated ArcGIS
REST feature service returning plain JSON — no shapefile parsing, no new
dependency, no manual step. Uses the 2023-24 layer since it's the most
recently published; school locations rarely change year to year, so
backfilling our already-loaded 2021-22 schools from it is a reasonable
approximation, not treated as exact for a given collection year.
"""

import requests

GEOCODE_QUERY_URL = (
    "https://nces.ed.gov/opengis/rest/services/K12_School_Locations/"
    "EDGE_GEOCODE_PUBLICSCH_2324/MapServer/0/query"
)
PAGE_SIZE = 2000  # matches the service's own maxRecordCount


def fetch_geocodes(url: str = GEOCODE_QUERY_URL) -> list[dict]:
    """Paginate through the full feature service, return [{nces_school_id, latitude, longitude}]."""
    rows = []
    offset = 0
    while True:
        resp = requests.get(
            url,
            params={
                "where": "1=1",
                "outFields": "NCESSCH,LAT,LON",
                "f": "json",
                "resultRecordCount": PAGE_SIZE,
                "resultOffset": offset,
            },
            timeout=60,
        )
        resp.raise_for_status()
        data = resp.json()
        features = data.get("features", [])
        if not features:
            break

        for feat in features:
            a = feat["attributes"]
            nces_id = a.get("NCESSCH")
            lat, lon = a.get("LAT"), a.get("LON")
            if nces_id and lat is not None and lon is not None:
                rows.append(
                    {
                        "nces_school_id": str(nces_id).zfill(12),
                        "latitude": lat,
                        "longitude": lon,
                    }
                )

        offset += len(features)
        if not data.get("exceededTransferLimit"):
            break

    return rows


def upsert_geocodes(conn, rows: list[dict]) -> dict:
    """Only updates schools that already exist (from the CCD load) — never
    inserts a bare lat/long-only row, since `schools` requires a full CCD
    directory record (name, state, nces_lea_id, etc. are NOT NULL)."""
    known = {r[0] for r in conn.execute("SELECT nces_school_id FROM schools")}
    matched = [r for r in rows if r["nces_school_id"] in known]

    conn.executemany(
        "UPDATE schools SET latitude = :latitude, longitude = :longitude WHERE nces_school_id = :nces_school_id",
        matched,
    )
    conn.commit()
    return {"fetched": len(rows), "matched": len(matched), "unmatched": len(rows) - len(matched)}
