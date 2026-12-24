# 0003: Grade reporting completeness against national peers

Status: Accepted (2026-08-11, METHOD_VERSION 1.0.0). Amended in 1.1.0: K-6 schools are compared with elementary schools, and K-8 schools have their own group.

## Context

The source data is self-reported. A school that files zero incidents looks
the same as a school where nothing happened, so ranking by incident rate
rewards schools that report nothing.

Method 0.2.0 had a "transparency grade" from A to F. In practice it counted
how many of three data modules were present, and 94.4% of schools received an
A, including 30,704 that reported zero incidents in every category and were
still published with a score. No code path could assign a D or an E.

The one check that could lower a grade compared a school with its own
district's average. That is circular: where no school in a district reports,
the expected count is near zero. Puerto Rico is a single district, so the
check could never fire there.

## Decision

Compare each school with schools like it across the whole country.

- **Peer group.** The roughly 1,500 schools nearest in enrollment
  (`PEER_WINDOW = 1500`) at the same level (elementary, K-8, middle or high).
- **Reference rate.** Among peers that reported something (more than
  `SILENT_RATE = 1.0` incident per 1,000 students), the 25th percentile of
  the incident rate (`PEER_QUANTILE = 0.25`). That is a low-reporting peer.
- **Expected incidents.** Reference rate times enrollment, over 1,000.
- **Base grade.** By incident categories reported: A for every category in
  the collection, B for at least 11 (`B_MIN_CATEGORIES`), F for none, else C.
- **Demotion.** A school of at least 25 students (`MIN_TESTABLE_ENROLLMENT`)
  reporting under a quarter of the reference rate (`UNDER_RATIO = 0.25`) is
  capped at C. It gets a D if it is 3 or more incidents short of expected
  (`D_SHORTFALL`), and an E if 10 or more short (`E_SHORTFALL`).
- **Untestable.** With no usable peer group, a silent record is capped at C.
- **Scoreable.** A safety score requires grade A or B and an enrollment of at
  least 25. Otherwise the site shows no score.
- **Safety score.** A national percentile among scoreable schools only.

The grade describes the record, not the school. "Is this school hiding
incidents?" cannot be proven. "Does this record support a claim of safety?"
can be answered from the data.

## Consequences

Good:

- All six grades are reachable. A silent record cannot earn an A or a score.
- The peer group ignores state lines on purpose. The share of schools that
  report nothing ranges from about 13% in some states to 96% in Puerto Rico,
  and a per-state baseline would treat that silence as normal.
- Thresholds are published on the methodology page, peer inputs are stored
  on each `scores` row, and enrollment ties are broken by school ID.

Bad:

- About 42% of schools show no score.
- The reference rate comes from self-reported data, so it under-flags.
- Fully virtual schools have no campus, so a zero is genuine, yet large ones
  still receive an E. The data has no virtual flag, so they are matched by
  name, left out of the baseline, and their pages carry a caveat
  ([#5](https://github.com/tyler-carey-001/school-safety-db/issues/5)).
- A school is placed by its highest grade only, so a school serving
  pre-kindergarten through grade 6 is compared with middle schools.
- Thresholds were fitted to one collection year, 2021-22.

## Alternatives considered

- **Keep the district-relative check.** Rejected as circular (see Context).
- **A state-relative baseline.** Rejected: a state effect is a reporting effect.
- **Fixed enrollment bands.** Rejected: a band puts a cliff at 799 vs 800.
- **Admit grade C as scoreable.** Rejected: silent schools would rank highest.

## Where to look

- `school_safety_db/pipeline/peers.py` (thresholds and rationale)
- `school_safety_db/pipeline/scoring.py` (`METHOD_VERSION`, `scoreable`)
- `tests/unit/test_peers.py`, `tests/unit/test_scoring.py`
