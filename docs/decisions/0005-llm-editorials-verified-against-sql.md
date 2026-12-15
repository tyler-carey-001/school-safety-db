# 0005: LLM-drafted editorials, verified against SQL

Status: Accepted (2026-08-11)

## Context

Each state page benefits from a few paragraphs of introduction: how many
schools the state has, how many could be scored, and which districts rank
well. Writing that by hand for every state and territory is slow. A language
model writes this kind of prose well.

The risk is specific. The site's claim to a reader is that every number
traces to a federal data collection. A model writing dozens of pages about
school safety will, at some point, state a number that is not in the data.
One invented figure about a real district would undermine the whole site.

## Decision

Use a model for wording only, offline, and check its output with code.

1. `state_facts()` computes every number for a state in SQL. No model is
   involved.
2. The model receives those facts and writes prose. The prompt tells it not
   to introduce any number and not to call any school or district dangerous.
3. `verify_draft()` extracts every number in the draft and rejects any that
   is not in the allowed set. `verify_district_names()` checks district
   names. `audit_draft()` checks structure: allowed HTML tags only, no
   leading or repeated `<h2>`, no markdown, balanced paragraphs.
4. A draft that fails any check is written with a `.REJECTED` suffix and a
   header listing the reasons.
5. Drafts go to `data/editorial_drafts/`. Page generation reads only
   `data/editorial_published/`. A person reviews a draft and copies it
   across. Nothing moves automatically.
6. Jurisdictions with no scoreable schools get a fixed template and no model
   call.

The model never runs at request time. The `anthropic` package is an optional
dependency, and nothing in the API or the page generators imports it.

## Consequences

Good:

- The check has caught a real error. In the first full run, one draft
  referred to "the other 262 districts", a subtraction the model did itself.
  The figure was arithmetically correct and was still rejected, because it
  was never computed by the pipeline.
- The allowed set is kept small. A test fails if it grows past 60 entries.

Bad:

- The verifier checks numbers and names, not meaning. A sentence can use only
  real figures and still be wrong. One draft compared a district's count of
  scored schools with the state's count of all schools. Only human review
  caught it, and the fix was a clearer label in the prompt.
- Derived figures that would be useful to a reader are forbidden unless they
  are added to `state_facts()` first.
- A small set of numbers is always allowed (method constants such as 1,500
  and 25, and digits inside a district's own name), so the verifier cannot
  catch misuse of those.
- Drafts and published files live in a directory that is not tracked by git.

## Alternatives considered

- **Write every editorial by hand.** The safest option, and too slow for one
  person across every state and territory.
- **Templates only, with no model.** Used for the jurisdictions with no data.
  For the rest, it produces pages that read identically.
- **Trust the prompt.** Rejected. An instruction is a request, not a check.
- **Generate text on request.** Rejected. It would put an unreviewed model
  between the data and the reader.

## Where to look

- `school_safety_db/pipeline/editorial.py`: `state_facts()`,
  `allowed_numbers()`, `verify_draft()`, `audit_draft()`, `draft_state()`
- `school_safety_db/pipeline/seo_pages.py`: `load_editorials()`
- `school_safety_db/cli.py`: the `draft-editorial` command
- `tests/unit/test_editorial.py`: fabricated and derived numbers are caught,
  the allowed set stays small, and the prompt rules survive edits
