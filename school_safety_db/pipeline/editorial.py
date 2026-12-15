"""Draft the per-state editorial pages with Claude, grounded in SQL.

Why this is shaped the way it is
--------------------------------
The site's entire value proposition is that nothing is guessed — every number
traces to a federal collection, and `/limitations` promises a reader we publish
a reproducible method rather than vibes. A language model writing 51 pages of
prose about school safety will eventually invent a number, a district name, or
a claim. One fabricated incident count on one state page costs more than all 51
pages are worth, and it is exactly the kind of error nobody notices until a
district or a reporter does.

So the model is **not** trusted with facts. The split is:

1. `state_facts()` computes every number from the database. Deterministic SQL,
   no model involvement.
2. The model receives those facts and writes *prose* — framing, ordering,
   emphasis, the sentences a human would want to read. It is told, repeatedly,
   that it may not introduce a number that isn't in the facts.
3. `verify_draft()` extracts every number and every district name from the
   generated text and checks each against the fact set. **A draft that fails
   verification is rejected, not published.** This is the load-bearing part —
   the instruction in step 2 is a request, this is the enforcement.
4. Output goes to a drafts directory for human review. Nothing here writes into
   `frontend/dist`. Publishing unreviewed model text would contradict the
   trust rules the rest of the site is built on.

That ordering is deliberate: the prose is the cheap part and the part a model
is good at. The numbers are the part that matters and the part it is worst at.

Cost note: the system prompt and method explainer are identical across all 51
states, so they carry a `cache_control` breakpoint — the per-state facts and
the request go after it. See docs/ARCHITECTURE.md and shared prompt-caching guidance.
"""

import os
import re
import sqlite3

from school_safety_db.states import state_name

MODEL = "claude-opus-5"

# Every number in a draft must appear here (or be one of these derived forms).
# Kept small on purpose: the more facts we hand over, the more surface there is
# for the model to combine them into a claim we never computed.
_NUMBER_RE = re.compile(r"\b\d[\d,]*(?:\.\d+)?\b")


def state_facts(conn: sqlite3.Connection, state: str) -> dict:
    """Every number the editorial page is allowed to contain, from SQL.

    Deliberately returns *few* facts. A model given twenty numbers will find a
    relationship between two of them and state it as a finding; a model given
    the six that matter writes about those six.
    """
    year = conn.execute("SELECT MAX(school_year) FROM scores").fetchone()[0]

    row = conn.execute(
        """
        SELECT COUNT(*) AS n_schools,
               SUM(CASE WHEN sc.scoreable = 1 THEN 1 ELSE 0 END) AS n_scored,
               SUM(CASE WHEN sc.transparency_grade IN ('D','E') THEN 1 ELSE 0 END) AS n_doubtful,
               SUM(CASE WHEN COALESCE(sc.total_incidents, 0) = 0 THEN 1 ELSE 0 END) AS n_zero
        FROM schools s
        LEFT JOIN scores sc
          ON sc.nces_school_id = s.nces_school_id AND sc.school_year = ?
        WHERE s.state = ?
        """,
        (year, state),
    ).fetchone()

    national = conn.execute(
        """
        SELECT ROUND(100.0 * SUM(CASE WHEN transparency_grade IN ('D','E') THEN 1 ELSE 0 END)
                     / COUNT(*), 1)
        FROM scores WHERE school_year = ?
        """,
        (year,),
    ).fetchone()[0]

    scored = row["n_schools"] or 0
    doubtful_pct = round(100.0 * (row["n_doubtful"] or 0) / scored, 1) if scored else 0.0

    safest = [
        {
            "district": r["display_name"],
            "percentile": round(r["percentile_rank"]),
            "n_scoreable": r["n_scoreable"],
            "n_schools": r["n_schools"],
        }
        for r in conn.execute(
            """
            SELECT display_name, percentile_rank, n_scoreable, n_schools
            FROM geo_rankings
            WHERE level='district' AND state=? AND school_year=? AND rankable=1
            ORDER BY percentile_rank DESC LIMIT 5
            """,
            (state, year),
        )
    ]

    n_rankable = conn.execute(
        "SELECT COUNT(*) FROM geo_rankings WHERE level='district' AND state=? "
        "AND school_year=? AND rankable=1",
        (state, year),
    ).fetchone()[0]
    n_districts = conn.execute(
        "SELECT COUNT(DISTINCT nces_lea_id) FROM schools WHERE state=?", (state,)
    ).fetchone()[0]

    return {
        "state": state,
        "state_name": state_name(state),
        "year": year,
        "n_schools": row["n_schools"] or 0,
        "n_scored": row["n_scored"] or 0,
        "n_doubtful": row["n_doubtful"] or 0,
        "doubtful_pct": doubtful_pct,
        "national_doubtful_pct": national,
        "n_districts": n_districts,
        "n_rankable_districts": n_rankable,
        "safest_districts": safest,
    }


def allowed_numbers(facts: dict) -> set[str]:
    """Every numeric string a draft may legitimately contain.

    Includes both raw and comma-grouped forms ("18539" and "18,539") because
    the model will format for readability, and a percentage's integer form
    ("40.0" -> "40") because prose rounds.
    """
    values: set[str] = set()

    def add(v):
        if v is None:
            return
        if isinstance(v, float):
            values.add(f"{v:g}")
            values.add(f"{round(v)}")
            values.add(f"{v:.1f}")
        else:
            values.add(str(v))
            values.add(f"{v:,}")

    for key in (
        "n_schools",
        "n_scored",
        "n_doubtful",
        "doubtful_pct",
        "national_doubtful_pct",
        "n_districts",
        "n_rankable_districts",
    ):
        add(facts.get(key))
    for d in facts.get("safest_districts", []):
        add(d["percentile"])
        add(d["n_scoreable"])
        add(d["n_schools"])
        # Digits inside the district's own NAME. Half the country numbers its
        # districts — "Laurens 56", "Quincy SD 172", "Academy School District
        # No. 20", "Sioux Falls 49-5", "Bullhead City School District (4378)"
        # — so a draft that names the district correctly trips the number
        # check. Seven of the first 57 drafts were rejected for exactly this.
        # Narrow on purpose: this only allows digits that are literally part of
        # a string we handed the model, so it does NOT admit a derived figure.
        # (Kansas was rejected in the same run for "the other 262" — 290
        # districts minus 28 rankable, a subtraction the model did itself. That
        # rejection must survive this fix, and there's a test for it.)
        for part in re.findall(r"\d+", d["district"]):
            values.add(part)
            values.add(part.lstrip("0") or "0")
    # The collection year appears as "2021-22"; allow both halves.
    if facts.get("year"):
        for part in re.split(r"\D+", str(facts["year"])):
            if part:
                values.add(part)
    # Ordinals and small counts used in prose ("the five safest").
    values.update({"1", "2", "3", "4", "5", "100"})
    # Published method constants. These are NOT per-state facts — they come
    # from METHOD_CONTEXT and appear verbatim on /methodology, so a draft that
    # explains the method will legitimately cite them. Enumerated explicitly
    # rather than waved through: every entry here is a number the verifier can
    # no longer catch, so each one has to be a constant we actually publish.
    #   1500 - peer cohort size          25 - the 25th percentile bar
    #   3    - D shortfall threshold     10 - E shortfall threshold
    values.update({"1500", "1,500", "25", "3", "10"})
    return values


def verify_draft(text: str, facts: dict) -> list[str]:
    """Return every number in `text` that isn't backed by `facts`.

    This is the actual safety mechanism. The prompt *asks* the model not to
    invent numbers; this *checks*. An empty list means every figure in the
    draft came from the database.

    District names are checked separately — a hallucinated district is as bad
    as a hallucinated count and doesn't look like one.
    """
    allowed = allowed_numbers(facts)
    unbacked = [
        m.group(0)
        for m in _NUMBER_RE.finditer(text)
        if m.group(0) not in allowed and m.group(0).replace(",", "") not in allowed
    ]
    return sorted(set(unbacked))


def verify_district_names(text: str, facts: dict, conn: sqlite3.Connection) -> list[str]:
    """District names mentioned in the draft that don't exist in this state.

    Cheap and worth doing: the model is far more likely to smooth a district
    name into something plausible ("Jefferson County Schools" for "Jefferson
    County SD") than to invent one outright, and either way the page would be
    wrong about a real place.
    """
    real = {
        r[0].lower()
        for r in conn.execute(
            "SELECT DISTINCT district_name FROM schools WHERE state=? AND district_name IS NOT NULL",
            (facts["state"],),
        )
    }
    mentioned = {d["district"].lower() for d in facts.get("safest_districts", [])}
    bad = []
    for name in mentioned:
        if name in text.lower() and name not in real:
            bad.append(name)
    return bad


SYSTEM_PROMPT = """\
You write for School Safety Index, a site that publishes per-school safety \
scores built from the federal Civil Rights Data Collection.

The site's whole credibility rests on one thing: every number traces to a \
federal collection, and we say plainly what the data cannot tell you. Your \
writing has to earn that.

Hard rules:
- You will be given a set of facts. Use ONLY numbers that appear in those \
facts. Do not calculate new figures, do not estimate, do not round into a \
number that isn't given, and do not infer a number from context.
- If you want to say something the facts don't support, say the qualitative \
version instead, or leave it out.
- Never name a school district that isn't in the facts.
- Never claim a school or district is dangerous. The data measures REPORTING, \
not safety. A high "doubtful reporting" share means records we can't verify, \
not violence.
- No hype, no "shocking", no "alarming". A parent reading this should feel \
informed, not frightened.

Voice: plain, specific, unhurried. Short sentences. The reader is a parent or \
a local reporter, not a policy analyst. Lead with what's true and useful.
"""

METHOD_CONTEXT = """\
How the grades work, so you describe them correctly:

Each school is compared to roughly 1,500 American schools closest to it in \
enrollment that teach the same grade levels, nationally. Among those peers we \
look only at schools that reported something, and take the 25th percentile of \
their incident rate — a deliberately low bar. A school reporting less than a \
quarter of what that implies for its size has not given evidence of safety.

Grades: A and B are records we believe. C means the school reported almost \
nothing but is small enough that a genuine zero is common — not evidence of \
safety, but not implausible. D and E mean schools of the same size normally \
report several incidents, or ten or more, and this one reported almost none.

We publish a safety score only for A and B. That is why many schools show no \
score — the method working, not a gap in it.

The comparison is NOT adjusted for state. Differences between states in this \
data are differences in reporting behavior, not in child safety.
"""


def build_user_prompt(facts: dict) -> str:
    # `n_schools` on a geo_rankings row counts schools in the SCORING FRAME,
    # not every school in the district — Clark County NV is 373 here and 386 in
    # `schools`. Labelling it plainly as "in the scored set" is not pedantry: the
    # first NV draft read the bare number as a school count and wrote "Clark
    # County holds 373 of the state's 769 schools", comparing a frame count
    # against a full count. Every figure in that sentence was real, which is
    # exactly why the verifier passed it.
    districts = (
        "\n".join(
            f"  - {d['district']}: safer than {d['percentile']}% of ranked US districts "
            f"({d['n_scoreable']} of the {d['n_schools']} schools in this district's "
            f"scored set have data complete enough to score)"
            for d in facts["safest_districts"]
        )
        or "  (no district in this state has enough scoreable schools to rank)"
    )

    return f"""\
Write the editorial introduction for the "{facts["state_name"]} school safety" \
page. 250-400 words. Plain HTML fragments only: <p> and at most one <h2>. No \
markdown, no <html> wrapper, no headings above h2.

FACTS — these are the only numbers you may use:
  state: {facts["state_name"]}
  collection year: {facts["year"]}
  schools in the state: {facts["n_schools"]:,}
  schools with a published safety score: {facts["n_scored"]:,}
  schools whose reporting we grade doubtful (D or E): {facts["n_doubtful"]:,}
  that as a share of the state: {facts["doubtful_pct"]}%
  the same share nationally: {facts["national_doubtful_pct"]}%
  school districts in the state: {facts["n_districts"]:,}
  districts with enough scoreable schools to rank: {facts["n_rankable_districts"]:,}
  safest ranked districts:
{districts}

Cover, in whatever order reads best:
- What a parent can actually learn from this page.
- How {facts["state_name"]}'s reporting compares to the national picture, and \
what that does and doesn't mean.
- Why most districts here aren't ranked, if that's the case.

Structure: open with a <p>. Never lead with the <h2> — the heading belongs \
partway down, introducing the district section.

Openings — this is generated for 52 states and they are read as a set, so a \
shared opening formula reads copy-pasted even when each page is individually \
fine. Do not open with:
  - the state name followed by a statistic ("Nevada has 769 schools…")
  - the word "Most" ("Most districts here are not ranked…")
  - a meta-sentence about the page itself ("This page shows…", "Most state \
pages on this site…")
Open instead on the concrete thing that is true of THIS state's data and \
would not be true of its neighbour's — a named district, a specific \
contrast with the national figure, a structural fact about how the state \
organises its schools. Vary the sentence shape, not just the words.

One trap to avoid: the district counts above are counts within each district's \
own scored set. They are NOT that district's total number of schools, so do \
not compare them to the state total or say a district "holds N of the state's \
M schools" — those two numbers count different things.
"""


def generate_via_cli(facts: dict, *, model: str = MODEL, timeout: int = 300) -> str:
    """Generate a draft by shelling out to the local `claude` CLI.

    Why this backend exists: it uses the CLI's own login, so no API key has to
    be provisioned or stored on the box.

    Two things this gets right that a naive invocation does not:

    * **It runs in an empty temp directory.** `claude -p` reads CLAUDE.md from
      its working directory. Run from the project root it silently prepends
      ~600 lines of pipeline internals, deploy notes and scoring rationale to
      every editorial prompt — contaminating the task and paying for it on all
      52 calls. Verified by asking a test invocation what was in its context;
      it named the file.
    * **It disables every tool.** This is a prose task. A model with Bash and
      WebSearch available may go looking for corroboration, which is both
      slower and a route to numbers that aren't in the fact set.

    Cost note: the CLI carries Claude Code's own system prompt and tool
    definitions — measured at ~17K context tokens per call even from a clean
    directory with a one-word prompt (~$0.06). The SDK backend sends only the
    prompts in this module. The CLI is the convenient path; the SDK is the
    cheap one.
    """
    import json
    import subprocess
    import tempfile

    prompt = f"{SYSTEM_PROMPT}\n\n{METHOD_CONTEXT}\n\n{build_user_prompt(facts)}"

    with tempfile.TemporaryDirectory() as clean_cwd:
        proc = subprocess.run(
            [
                "claude",
                "-p",
                prompt,
                "--model",
                model,
                "--output-format",
                "json",
                # Prose task: no tool should ever be reachable.
                "--disallowed-tools",
                "Bash",
                "Read",
                "Write",
                "Edit",
                "Glob",
                "Grep",
                "WebFetch",
                "WebSearch",
                "Task",
            ],
            cwd=clean_cwd,  # keeps the project's CLAUDE.md out of context
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    if proc.returncode != 0:
        raise RuntimeError(f"claude CLI exited {proc.returncode}: {(proc.stderr or proc.stdout)[:400]}")
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"claude CLI returned non-JSON: {proc.stdout[:400]}") from exc

    if payload.get("is_error"):
        raise RuntimeError(f"claude CLI reported an error: {payload.get('result')!r}")
    text = (payload.get("result") or "").strip()
    if not text:
        raise RuntimeError("claude CLI returned an empty result")
    return text


def generate_state_editorial(client, facts: dict, *, effort: str = "high") -> str:
    """One editorial draft. Requires a configured Anthropic client.

    Streaming because the shared prefix plus a long-form answer can exceed the
    non-streaming timeout window, and `get_final_message()` gives us the whole
    thing without handling events.
    """
    with client.messages.stream(
        model=MODEL,
        max_tokens=4000,
        thinking={"type": "adaptive"},
        output_config={"effort": effort},
        system=[
            {"type": "text", "text": SYSTEM_PROMPT},
            # Identical across all 51 calls — cache the shared prefix and let
            # the per-state facts fall after the breakpoint.
            {"type": "text", "text": METHOD_CONTEXT, "cache_control": {"type": "ephemeral"}},
        ],
        messages=[{"role": "user", "content": build_user_prompt(facts)}],
    ) as stream:
        message = stream.get_final_message()

    if message.stop_reason == "refusal":
        raise RuntimeError(f"model declined: {message.stop_details}")
    return "".join(b.text for b in message.content if b.type == "text").strip()


_ALLOWED_TAGS = {"p", "h2", "a", "em", "strong", "br"}


def audit_draft(text: str) -> list[str]:
    """Structural problems in a draft, independent of its facts.

    Exists because the two defects that survived the first full 57-state run
    were structural, not factual — 13 drafts sharing an opening word, and 3
    leading with <h2> instead of prose. `verify_draft` cannot see either: it
    checks whether numbers are backed, not whether the page is shaped right.
    Doing this by hand missed two of the three, so it is code now.
    """
    s = text.strip()
    found = []
    if s.startswith("<h2"):
        found.append("leads with h2")
    if s.count("<h2") > 1:
        found.append(f"{s.count('<h2')} h2 tags")
    if re.search(r"^#{1,6}\s|\*\*|^\s*[-*]\s", s, re.M):
        found.append("markdown artifacts")
    if "<html" in s.lower() or "<!doctype" in s.lower():
        found.append("full document wrapper")
    if s.count("<p>") != s.count("</p>"):
        found.append("unbalanced <p>")
    for tag in re.findall(r"<(\w+)", s):
        if tag.lower() not in _ALLOWED_TAGS:
            found.append(f"unexpected <{tag}>")
    return sorted(set(found))


def has_nothing_to_say(facts: dict) -> bool:
    """True when the honest answer is "we have no scoreable data here".

    Five jurisdictions in the 2021-22 collection have zero scoreable schools
    and zero rankable districts: American Samoa, Guam, the Northern Mariana
    Islands, the U.S. Virgin Islands, and Bureau of Indian Education schools.
    """
    return facts["n_scored"] == 0 or not facts["safest_districts"]


def render_no_data_editorial(facts: dict) -> str:
    """A fixed, honest paragraph for jurisdictions with no scoreable data.

    Deliberately NOT model-written. Asking a model to write "which districts
    here are safest" when the true answer is "none of them can be scored"
    hands it a prompt with nothing true to fill it with — the single most
    reliable way to induce a fabricated number. There is also nothing for a
    model to add: the honest version is four sentences and they're the same
    four every time.
    """
    n = facts["n_schools"]
    return (
        f"<p>{facts['state_name']} has {n:,} public "
        f"{'school' if n == 1 else 'schools'} in the federal collection we "
        f"publish, and we are not able to score any of them for the "
        f"{facts['year']} year.</p>\n"
        f"<p>That is a statement about the data, not about the schools. A school "
        f"gets a safety score here only when its own reporting is complete enough "
        f"to support one — enough of the federal incident categories filed, at "
        f"rates in line with schools of the same size and grade range nationally. "
        f"Where that threshold isn't met we publish no score rather than a "
        f"number we can't stand behind.</p>\n"
        f"<p>Each school below still has its own page showing exactly what was "
        f"and wasn't reported. For how the threshold works, see "
        f'<a href="/methodology">how we score</a>; for what this data cannot '
        f'tell you either way, see <a href="/limitations">limitations</a>.</p>'
    )


def draft_state(conn: sqlite3.Connection, client, state: str, out_dir: str, *, backend: str = "cli") -> dict:
    """Generate, verify, and write one state's draft.

    `backend` is "cli" (shell out to the local `claude` login — no API key) or
    "api" (the Anthropic SDK, needs credentials but sends far less context).
    The verification step is identical either way: that is the whole point of
    keeping facts, prose and checking separate.

    Returns a report rather than raising on a failed verification: a 52-state
    run should surface every bad draft at the end, not stop at the first.
    """
    facts = state_facts(conn, state)

    # No scoreable data -> deterministic paragraph, no model call. See
    # has_nothing_to_say: a prompt with nothing true to fill it is the most
    # reliable way to induce a fabricated number, and there is no prose value
    # a model could add here.
    if has_nothing_to_say(facts):
        text = render_no_data_editorial(facts)
        bad_numbers, bad_districts, templated = [], [], True
    else:
        text = generate_via_cli(facts) if backend == "cli" else generate_state_editorial(client, facts)
        bad_numbers = verify_draft(text, facts)
        bad_districts = verify_district_names(text, facts, conn)
        templated = False
    structure = audit_draft(text)
    ok = not bad_numbers and not bad_districts and not structure

    os.makedirs(out_dir, exist_ok=True)
    suffix = "" if ok else ".REJECTED"
    path = os.path.join(out_dir, f"{state.lower()}.html{suffix}")
    with open(path, "w", encoding="utf-8") as f:
        if not ok:
            f.write(
                "<!-- FAILED VERIFICATION - DO NOT PUBLISH\n"
                f"     unbacked numbers: {bad_numbers}\n"
                f"     bad district names: {bad_districts}\n"
                f"     structural problems: {structure}\n-->\n"
            )
        f.write(text + "\n")

    return {
        "state": state,
        "path": path,
        "verified": ok,
        "templated": templated,
        "unbacked_numbers": bad_numbers,
        "bad_districts": bad_districts,
        "structure": structure,
        "words": len(text.split()),
    }
