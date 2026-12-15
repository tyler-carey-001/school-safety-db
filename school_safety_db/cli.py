"""Command-line interface for School Safety DB."""

import typer

from school_safety_db import migrations
from school_safety_db.config import settings
from school_safety_db.database import SCHEMA_PATH, get_conn, init_db
from school_safety_db.pipeline import (
    ccd,
    crdc_process,
    geocode,
    loader,
    rankings,
    scoring,
    seed,
    seo_pages,
    static_pages,
    zhvi,
)

app = typer.Typer(name="school-safety-db", help="School safety incident data, normalized and scored.")


@app.command()
def init():
    """Initialize the database (create tables, seed reference data)."""
    init_db()
    conn = get_conn()
    try:
        seed.seed_reference_tables(conn)
        result = migrations.migrate(conn)
        if result["applied"]:
            for version, name in result["applied"]:
                typer.echo(f"  applied migration {version:03d}_{name}")
    finally:
        conn.close()
    typer.echo("Database initialized.")


@app.command("seed-sample")
def seed_sample():
    """Create an empty DB and load the checked-in sample (fixtures/sample.sql).

    For trying the app without the full federal downloads: about 216 schools
    in four whole districts (NV, RI, DE), with real scores copied from a
    national run.
    """
    init_db()
    conn = get_conn()
    try:
        seed.seed_reference_tables(conn)
        try:
            counts = seed.load_sample(conn)
        except RuntimeError as e:
            typer.echo(f"seed-sample: {e}", err=True)
            raise typer.Exit(1) from None
    finally:
        conn.close()
    typer.echo("Sample loaded: " + ", ".join(f"{n:,} {t}" for t, n in counts.items()))


@app.command()
def migrate(
    dry_run: bool = typer.Option(False, "--dry-run", help="List pending migrations without applying them"),
    check: bool = typer.Option(
        False,
        "--check",
        help="Also diff this DB against a fresh one built from schema.sqlite.sql; "
        "exit 1 on drift (a column added to the schema file with no matching migration)",
    ),
):
    """Apply pending schema migrations from sql/migrations/.

    `init` runs this too. Needed as its own command because init_db()'s
    CREATE TABLE IF NOT EXISTS can never alter an already-deployed table —
    see school_safety_db/migrations.py.
    """
    conn = get_conn()
    try:
        result = migrations.migrate(conn, dry_run=dry_run)

        if dry_run:
            if result["pending"]:
                typer.echo(f"{len(result['pending'])} pending migration(s):")
                for version, name in result["pending"]:
                    typer.echo(f"  {version:03d}_{name}")
            else:
                typer.echo("No pending migrations.")
        elif result["applied"]:
            for version, name in result["applied"]:
                typer.echo(f"Applied {version:03d}_{name}")
        else:
            typer.echo("No pending migrations.")

        typer.echo(f"Schema version: {migrations.current_version(conn)}")

        if check:
            drift = migrations.schema_drift(conn, SCHEMA_PATH.read_text())
            if drift:
                typer.echo("\nSchema drift vs. a fresh schema.sqlite.sql build:")
                for table, diff in sorted(drift.items()):
                    if diff["missing"]:
                        typer.echo(f"  {table}: missing {sorted(diff['missing'])}")
                    if diff["extra"]:
                        typer.echo(f"  {table}: extra {sorted(diff['extra'])}")
                raise typer.Exit(code=1)
            typer.echo("Schema matches schema.sqlite.sql.")
    finally:
        conn.close()


@app.command("download-ccd")
def download_ccd(school_year: str = typer.Option(None, "--school-year")):
    """Print instructions for the (manual) NCES CCD download."""
    year = school_year or settings.ccd_school_year
    typer.echo(ccd.download_ccd_instructions(year))


@app.command("load-ccd")
def load_ccd(
    directory_file: str = typer.Option(..., "--directory-file", help="CCD school directory CSV"),
    membership_file: str | None = typer.Option(
        None,
        "--membership-file",
        help="CCD student membership CSV (optional — NCES has no stable link for "
        "this component for every year; if omitted, enrollment for school_years "
        "falls back to whatever CRDC itself reports via load-incidents)",
    ),
    school_year: str = typer.Option(None, "--school-year"),
):
    """Load NCES CCD directory (+ optional membership) files into schools/school_years."""
    year = school_year or settings.ccd_school_year
    init_db()
    conn = get_conn()
    try:
        school_rows = ccd.load_directory_csv(directory_file)
        n_schools = ccd.upsert_schools(conn, school_rows)
        typer.echo(f"Upserted {n_schools:,} schools from {directory_file}")

        if membership_file:
            year_rows = ccd.load_membership_csv(membership_file, year)
            n_years = ccd.upsert_school_years(conn, year_rows)
            typer.echo(f"Upserted {n_years:,} school_years rows for {year}")
        else:
            typer.echo(
                "No --membership-file given — school_years.enrollment will be "
                "filled in from CRDC's own enrollment figures by load-incidents instead."
            )
    finally:
        conn.close()


@app.command("process-crdc")
def process_crdc(
    data_dir: str = typer.Option(..., "--data-dir", help="Directory of CRDC public-use CSVs"),
    out: str = typer.Option("data/processed", "--out"),
    school_year: str = typer.Option(None, "--school-year"),
    list_columns: bool = typer.Option(False, "--list-columns"),
):
    """Process CRDC CSVs into incidents_normalized.csv + scores.csv.

    Run with --list-columns FIRST and reconcile crdc_process.COLUMN_MAP
    against the real codebook before trusting output for a new year.
    """
    if list_columns:
        crdc_process.list_columns(data_dir)
        return
    year = school_year or settings.crdc_school_year
    incidents_path, scores_path = crdc_process.process(data_dir, out, year)
    typer.echo(f"Wrote {incidents_path}\nWrote {scores_path}")


@app.command("load-incidents")
def load_incidents(
    incidents_csv: str = typer.Option(..., "--incidents-csv"),
    scores_csv: str = typer.Option(..., "--scores-csv"),
    source: str = typer.Option("CRDC", "--source"),
):
    """Load crdc_process output CSVs into the incidents/scores tables."""
    init_db()
    conn = get_conn()
    try:
        i_result = loader.load_incidents(conn, incidents_csv, source)
        typer.echo(
            f"incidents: loaded {i_result['loaded']:,}, skipped {i_result['skipped_orphans']:,} orphan school IDs"
        )
        if i_result["orphan_ids"]:
            typer.echo(f"  sample orphans: {i_result['orphan_ids']}")

        s_result = loader.load_scores(conn, scores_csv)
        typer.echo(
            f"scores: loaded {s_result['loaded']:,}, skipped {s_result['skipped_orphans']:,} orphan school IDs"
        )
    finally:
        conn.close()


@app.command("download-zhvi")
def download_zhvi(
    out: str = typer.Option("data/raw/zhvi/City_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv", "--out"),
):
    """Download Zillow's City ZHVI CSV — fully scriptable, no manual step
    (unlike CCD/CRDC's dynamic portals)."""
    import os

    os.makedirs(os.path.dirname(out), exist_ok=True)
    path = zhvi.download_zhvi(out)
    typer.echo(f"Downloaded ZHVI CSV to {path}")


@app.command("load-zhvi")
def load_zhvi(csv: str = typer.Option(..., "--csv")):
    """Load a downloaded ZHVI CSV into home_values_zhvi."""
    init_db()
    conn = get_conn()
    try:
        result = zhvi.load_zhvi_csv(csv)
        n = zhvi.upsert_home_values(conn, result["rows"])
        typer.echo(
            f"Upserted {n:,} home-value rows; skipped {result['skipped_blank_value']:,} blank-value rows"
        )
    finally:
        conn.close()


@app.command("compute-scores")
def compute_scores(
    school_year: str = typer.Option(None, "--school-year"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Compute and report without writing"),
    verify: bool = typer.Option(
        False,
        "--verify",
        help="Diff against the scores already in the DB and report per-field mismatches",
    ),
):
    """Compute per-school scores from the DATABASE (incidents + schools + enrollment).

    Replaces the scoring half of `process-crdc`, which needed an 800MB CRDC
    re-parse to change a formula. Run after `load-incidents`, before
    `compute-rankings`. See pipeline/scoring.py.
    """
    year = school_year or settings.crdc_school_year
    conn = get_conn()
    try:
        result = scoring.compute_and_store(conn, year, dry_run=dry_run, verify=verify)
    finally:
        conn.close()

    if result["schools"] == 0:
        typer.echo(f"No incidents found for {year} — nothing to score.")
        raise typer.Exit(code=1)

    pct = 100 * result["scoreable"] / result["schools"]
    typer.echo(f"Scored {result['schools']:,} schools; {result['scoreable']:,} scoreable ({pct:.1f}%)")

    v = result["verification"]
    if v:
        typer.echo(
            f"\nVerification vs. stored scores "
            f"({v['compared_rows']:,} common rows; "
            f"{v['only_in_stored']:,} only stored, {v['only_in_fresh']:,} only fresh)"
        )
        for field, n in v["mismatches"].items():
            mark = "OK  " if n == 0 else "DIFF"
            typer.echo(f"  [{mark}] {field:<20} {n:,} mismatched")
        d = v["safety_score_drift"]
        typer.echo(
            f"  [INFO] safety_score       {d['exact']:,}/{d['compared']:,} identical, "
            f"max drift {d['max']:.1f}, mean {d['mean']:.3f}, p99 {d['p99']:.1f}"
        )
        typer.echo(
            "  (safety_score is a percentile over the scored pool; it moves when "
            "the pool size changes — see pipeline/scoring.py)"
        )
        if not v["exact_fields_match"]:
            raise typer.Exit(code=1)

    if dry_run:
        typer.echo("\nDry run — nothing written.")
    else:
        typer.echo(f"Wrote {result['written']:,} score rows.")


@app.command("compute-rankings")
def compute_rankings(
    school_year: str = typer.Option(None, "--school-year"),
    min_scoreable: int = typer.Option(rankings.MIN_RANKABLE_SCOREABLE, "--min-scoreable"),
):
    """Batch-compute state/district/city safety rankings + ZHVI affordability join."""
    year = school_year or settings.crdc_school_year
    init_db()
    conn = get_conn()
    try:
        result = rankings.compute_all_rankings(conn, year, min_scoreable)
        for level in ("state", "district", "city"):
            r = result[level]
            typer.echo(
                f"{level}: {r['rows']:,} rows, {r['rankable']:,} rankable (>= {min_scoreable} scoreable schools)"
            )
        z = result["zhvi_match"]
        typer.echo(
            f"zhvi match: {z['matched']:,}/{z['total_rankable_cities']:,} rankable cities ({z['match_rate']:.1f}%)"
        )
    finally:
        conn.close()


@app.command("load-geocodes")
def load_geocodes():
    """Backfill schools.latitude/longitude from NCES's public geocode
    service — fully scriptable, no manual step (see pipeline/geocode.py)."""
    conn = get_conn()
    try:
        rows = geocode.fetch_geocodes()
        result = geocode.upsert_geocodes(conn, rows)
        typer.echo(
            f"Fetched {result['fetched']:,} geocodes, matched {result['matched']:,} "
            f"schools, {result['unmatched']:,} unmatched (schools not in our current CCD load)"
        )
    finally:
        conn.close()


@app.command("generate-static-pages")
def generate_static_pages(
    out: str = typer.Option("frontend/dist/schools", "--out"),
):
    """Render real, crawlable HTML for every school (see pipeline/static_pages.py
    for why the SPA alone isn't enough for SEO). Run AFTER `npm run build` —
    vite empties its dist/ dir on every build, so this must generate into
    dist/ last, not before."""
    conn = get_conn()
    try:
        result = static_pages.generate_all_school_pages(conn, out)
        typer.echo(
            f"Wrote {result['pages_written']:,} static pages to {out} "
            f"(of {result['total_schools']:,} schools)"
        )
    finally:
        conn.close()


@app.command("generate-geo-pages")
def generate_geo_pages(
    out: str = typer.Option("frontend/dist", "--out", help="Built frontend dist dir"),
):
    """Render static city pages (/cities/{st}/{slug}), state ranking pages
    (/states/{st}), the states index (/states) and the methodology page
    (/methodology). Same run-AFTER-`npm run build` rule as
    generate-static-pages — vite empties dist/."""
    conn = get_conn()
    try:
        result = seo_pages.generate_geo_pages(conn, out)
        typer.echo(
            f"Wrote {result['cities']:,} city pages, {result['states']} state pages, "
            f"states index and methodology page to {out}"
        )
    finally:
        conn.close()


@app.command("generate-sitemap")
def generate_sitemap(
    out: str = typer.Option("frontend/dist", "--out", help="Built frontend dist dir"),
):
    """Write sitemap.xml (+ shards) and robots.txt covering every school,
    city, and state page. Run last, after both page generators."""
    conn = get_conn()
    try:
        result = seo_pages.generate_sitemap(conn, out)
        typer.echo(f"Sitemap: {result['urls']:,} URLs in {result['shards']} shard(s) + robots.txt in {out}")
    finally:
        conn.close()


@app.command()
def stats():
    """Show database summary counts."""
    from school_safety_db.web.queries import get_stats

    conn = get_conn()
    try:
        s = get_stats(conn)
    finally:
        conn.close()

    print(f"""
{"=" * 45}
 School Safety DB — Database Statistics
{"=" * 45}

 Schools:                  {s["schools"]:,}
 Scored schools:           {s["scored_schools"]:,}
 Insufficient-data schools:{s["insufficient_data_schools"]:,}
 Incident rows:            {s["incident_rows"]:,}
""")


@app.command()
def serve(
    port: int = typer.Option(8000, "--port", "-p"),
    host: str = typer.Option("0.0.0.0", "--host", "-h"),
    reload: bool | None = typer.Option(None, "--reload/--no-reload"),
    workers: int = typer.Option(1, "--workers", "-w"),
):
    """Launch the FastAPI web server."""
    import uvicorn

    if reload is None:
        reload = settings.app_env == "development"

    init_db()
    typer.echo(f"Starting web server on http://{host}:{port} (env={settings.app_env}, reload={reload})")

    uvicorn_kwargs: dict = dict(
        app="school_safety_db.web.api:app",
        host=host,
        port=port,
        reload=reload,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
    if not reload and workers > 1:
        uvicorn_kwargs["workers"] = workers

    uvicorn.run(**uvicorn_kwargs)


@app.command()
def draft_editorial(
    state: str = typer.Option(None, "--state", help="Two-letter code; omit for every state"),
    out: str = typer.Option("data/editorial_drafts", "--out", help="Where drafts are written"),
    backend: str = typer.Option(
        "cli",
        "--backend",
        help="'cli' shells out to the local `claude` login (no API key); "
        "'api' uses the Anthropic SDK (needs credentials, ~17K fewer context tokens/call)",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Build facts and prompts and report token/cost estimates without calling the API",
    ),
):
    """Draft the per-state editorial intros with Claude, grounded in SQL.

    Writes DRAFTS for human review — it never touches frontend/dist. Every
    number in a draft is verified against the database before the file is
    kept; a draft that fails is written with a .REJECTED suffix and a header
    naming the unbacked figures. See pipeline/editorial.py for why the model
    is not trusted with facts.

    Needs Anthropic credentials (ANTHROPIC_API_KEY, or an `ant auth login`
    profile) and `pip install -e ".[editorial]"`.
    """
    from school_safety_db.pipeline import editorial as ed
    from school_safety_db.pipeline.indexing import state_page_keys

    # --dry-run validates every state's facts and prompt without spending a
    # token or needing credentials. Worth running first: a state whose facts
    # query returns something degenerate (no rankable districts, no scored
    # schools) is better found here than 40 API calls into a 57-state run.
    if dry_run:
        conn = get_conn()
        try:
            states = [state.upper()] if state else state_page_keys(conn)
            issues = []
            for st in states:
                facts = ed.state_facts(conn, st)
                prompt = ed.build_user_prompt(facts)
                allowed = ed.allowed_numbers(facts)
                note = []
                if not facts["safest_districts"]:
                    note.append("no rankable districts")
                if facts["n_scored"] == 0:
                    note.append("no scored schools")
                if len(allowed) > 60:
                    note.append(f"allowed set {len(allowed)} > 60")
                typer.echo(
                    f"  {st}: {facts['n_schools']:>6,} schools, {facts['n_scored']:>6,} scored, "
                    f"{facts['doubtful_pct']:>5}% doubtful, {len(facts['safest_districts'])} districts, "
                    f"prompt {len(prompt):>5} chars" + (f"   <-- {', '.join(note)}" if note else "")
                )
                if note:
                    issues.append((st, note))
            typer.echo(f"\n{len(states)} states validated, {len(issues)} with notes.")
            for st, note in issues:
                typer.echo(f"  {st}: {', '.join(note)}")
            typer.echo("\nDry run only - no API calls made, no drafts written.")
        finally:
            conn.close()
        return

    client = None
    if backend == "api":
        try:
            import anthropic
        except ImportError:
            typer.echo('anthropic SDK not installed - run: pip install -e ".[editorial]"')
            raise typer.Exit(1) from None
        client = anthropic.Anthropic()
    elif backend != "cli":
        typer.echo(f"unknown backend {backend!r} - use 'cli' or 'api'")
        raise typer.Exit(1)

    conn = get_conn()
    try:
        states = [state.upper()] if state else state_page_keys(conn)
        results = []
        for st in states:
            typer.echo(f"  drafting {st}...")
            try:
                results.append(ed.draft_state(conn, client, st, out, backend=backend))
            except Exception as exc:  # one bad state must not kill a 51-state run
                typer.echo(f"    FAILED: {exc}")
                results.append({"state": st, "verified": False, "error": str(exc)})
    finally:
        conn.close()

    ok = [r for r in results if r.get("verified")]
    bad = [r for r in results if not r.get("verified")]
    typer.echo(f"\n{len(ok)} verified, {len(bad)} rejected. Drafts in {out}/")
    for r in bad:
        detail = r.get("error") or f"unbacked {r.get('unbacked_numbers')} {r.get('bad_districts')}"
        typer.echo(f"  REJECTED {r['state']}: {detail}")
    typer.echo("\nDrafts are unreviewed model output. Read them before publishing.")


if __name__ == "__main__":
    app()
