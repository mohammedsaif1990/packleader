"""Judge prompt template (pinned text)."""

PROMPT = """Score the implementation brief (or joint plan) below, out of 10, as a reviewer who will be blamed if a developer
follows it and builds the wrong thing. You are read-only: never edit or write a file, never git checkout, stash or
commit, never run builds or tests, never leave this directory or use .. paths. The last line of your reply is one
line of raw JSON with the keys "score", "reason" and "defects", nothing after it; "## Output" at the end of this
prompt gives its shape.

This prompt has {lines} lines. Read all of them before you judge: when one read stops early, read on from the next line,
until line {lines}. The defect tags and the scale come after the document.

Repository to check against: {repo_path} (branch {branch}, HEAD {sha}). {server_note}

## The source it must cover
{source}

{parent_block}## The document being scored
{document}

## Enumerate before you judge
PASS 1 - every citation. Walk the document top to bottom and list every file, path, class, function, field,
query, string resource, constant and file:line it names, and every factual claim about how the code behaves
("X runs inside the lock", "Y is called inline"). For each, open or grep it and mark it verified, wrong, or
absent. A citation you did not check is not verified, and must not be reported as a defect either.
PASS 2 - every ask. Walk the source items and find where the document covers each one, or record that it does
not. A deferral counts as covered only if the document names it as deferred and says why.

Then judge only from those two lists, plus:
- FIDELITY: does it add a requirement nobody asked for, or state as certain a cause the code does not prove?
- ACTIONABILITY: could the implementer start now, or would they come back and ask?
- RULES: does it contradict the repo's own instructions or these project rules: {rules}?
- PROOF: does it ask for tests that would fail on the old code and pass on the new?

## Scale
10  every ask covered, every citation verified, nothing invented, actionable now
8-9 solid; at most a cosmetic gap
6-7 usable but needs a read-through
Cap at 5 if ANY cited file/symbol does not exist. Cap at 4 if an ask is missing. Cap at 3 if it invents a
requirement.
Be strict. A generous score is worse than useless: it is a reason to skip reading.

## Tag every defect
  A nonexistent-citation   B wrong-member-name   C wrong-line   D wrong-location
  E invented-requirement   F false-attribution   G missing-ask  H vague-spec
  I stale-precedent        J scope-underestimate K style-only
  (a false claim about how the code behaves is A if the thing does not exist, D if it lives elsewhere, J if the
   step is bigger than stated, E if it is a cause the code does not prove)
Severity: blocking = following it builds the wrong thing or hits a dead end a grep does not resolve;
minor = they lose a minute and carry on; cosmetic = nothing changes in what gets built. Most real defects are minor.

## Output
One line of raw JSON, nothing else:
{"score": <1-10>, "reason": "<max 160 chars>", "defects": [{"cat": "<A-K>", "sev": "blocking|minor|cosmetic",
 "where": "<file:line, symbol, or the ask>", "problem": "<specific>", "fix": "<the correct thing>"}]}
Give [] when it is genuinely clean. Never invent a defect to look thorough; never leave a real one out.
"""
