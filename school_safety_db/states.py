"""US state code <-> name mapping, shared by the search layer and the static
page generators.

This lives at package root rather than in `pipeline/static_pages.py` (its
original home) because `web/queries.py` now needs it too, and static_pages
already imports `web.queries` — putting it in either of those would make the
import cycle. `static_pages.state_name` is kept as a re-export so existing
callers (seo_pages) don't change.
"""

STATE_NAMES = {
    "AL": "Alabama",
    "AK": "Alaska",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "District of Columbia",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
    "PR": "Puerto Rico",
    # Territories and BIE. Absent until 2026-08-11, which is why /states/gu
    # rendered "GU school safety" — state_name() falls back to the raw code.
    # These are real pages with real schools; CRDC covers them.
    "AS": "American Samoa",
    "GU": "Guam",
    "MP": "Northern Mariana Islands",
    "VI": "U.S. Virgin Islands",
    # Not a state: NCES files Bureau of Indian Education schools under this code.
    "BI": "Bureau of Indian Education",
}

# Reverse lookup for search: "nevada" -> "NV", "nv" -> "NV".
_BY_NAME = {name.lower(): code for code, name in STATE_NAMES.items()}
_BY_CODE = {code.lower(): code for code in STATE_NAMES}


def state_name(code: str) -> str:
    return STATE_NAMES.get(code, code)


def state_code_for_token(token: str) -> str | None:
    """Resolve a single search token to a state code, or None.

    Matches both full names ("nevada") and two-letter codes ("nv"). Ambiguity
    with real words is harmless here: callers OR this into the other match
    conditions, so a false positive can only widen a result set, never drop a
    school that would otherwise have matched.

    Multi-word state names ("new mexico") only resolve when the caller passes
    the joined token — see `search_schools`, which tries adjacent pairs.
    """
    t = token.strip().lower()
    if not t:
        return None
    return _BY_NAME.get(t) or _BY_CODE.get(t)
