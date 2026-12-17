# One real round

This page is the record of one Packleader round, made on 2026-12-16 with the released `pl` 0.0.21
on Windows 11 in Git Bash. The animation in the README is cut from it.

What you should know before you read it:

- **The repository is a toy.** It holds a `Cart` class with two methods, and three tests.
- **One mistake is staged.** We wrote a wrong line number into the first version of the brief on
  purpose, to show the cite check. Everything after that is what happened.
- **The output is not edited.** The one exception is the folder above `shop`, which is shortened
  to `~`.
- **A Claude Code session ran the commands** and wrote the brief, as in normal use. The judge and
  the implementer were the `claude` command line tool.
- **This was the second attempt.** The first one failed three times, and those failures are at
  the [end of this page](#the-first-attempt).
- The recorder set `PACKLEADER_NO_HOOK=1`, so this run added no hooks to `~/.claude/settings.json`.

All `pl` commands together took 95 seconds. The judge took 14 of them and the implementer 61.

The request, in `audit/01-add-discount/source.md`:

```text
# Source: add-discount

1. Add an optional percent discount to `Cart.total()`.
2. A discount outside 0 to 100 raises ValueError.
3. Add tests.
```

## 1. Set up

```text
~/shop $ pl init --product shop --member app:implementer
created .packleader\product.toml
next: pl config check --root .
```

<sub>exit code 0, 2 s</sub>

`pl init` writes the member. We added the gate, the test command and the implementer role by
hand, as the [manual](https://github.com/mohammedsaif1990/packleader/blob/main/docs/manual.md#set-up-a-project)
says. The file without its comments:

```toml
version = "0.0.21"
schema = 1
product = "shop"
[members.app]
role = "implementer"
base = "main"
gates = { test = "python -m unittest discover -s tests" }
test_cmd = "python -m unittest {tests}"
[roles.implementer]
agent = "claude"
```

```text
~/shop $ pl config check
ok: product shop, 1 member(s), 1 host(s)
```

<sub>exit code 0</sub>

```text
~/shop $ pl rules install --root .
created: CLAUDE.md
```

<sub>exit code 0</sub>

## 2. Plan

```text
~/shop $ pl plan new add-discount
created audit\01-add-discount
  plan.md
  source.md
  tracker.md
  brief_app_r1.md
```

<sub>exit code 0</sub>

The session then wrote the request into `source.md` and filled in the plan and the brief. The
full brief is [below](#the-brief).

## 3. The cite check

The brief said that `Cart.total` is at `shop/cart.py:88`. The file has 20 lines.

```text
~/shop $ pl judge gate audit/01-add-discount/brief_app_r1.md
- cite: shop/cart.py:88 beyond end of file (20 lines)
GATE: fail 1 problems
```

<sub>exit code 1</sub>

No model was called for this. The fix is one line of the brief:

```diff
12c12
< - `Cart.total` at `shop/cart.py:88`, no callers outside tests (grep `total(` over `*.py`: 3 hits, 1 definition and 2 calls in `tests/test_cart.py`).
---
> - `Cart.total` at `shop/cart.py:18`, no callers outside tests (grep `total(` over `*.py`: 3 hits, 1 definition and 2 calls in `tests/test_cart.py`).
```

## 4. The judge

```text
~/shop $ pl judge run --source audit/01-add-discount/source.md audit/01-add-discount/brief_app_r1.md
GATE: ok
judge try 1/3: job j20261216-160310-judge-brief_app_r1-t1
model score 9 | All citations check out and both asks are covered. Only small gaps: no listed test for discount=0, and the type of discount is unspecified.
- H/cosmetic (-0) Tests T1-T3 vs Do 2: Do 2 asks for a bound-0 test, but T1-T3 only list discount=100 and the two out-of-range values. The 0 case is unpinned (it is the default, so it passes on the base code anyway). => Add T4: total(discount=0) equals the plain sum. It is not red on base, so mark it as a regression pin.
COMPUTED 10
RESULT: ok 10
```

<sub>exit code 0, 14 s</sub>

`model score` is the judge model's own number. `COMPUTED` is the score that `pl` works out from
the findings, and it decides: 8 or more passes. The one finding is cosmetic and costs nothing.

Two things in this verdict are worth a second look. The judge wrote "both asks" although the
request has three, which is a slip by the model. And its finding is fair: the brief asked for a
test of the bound 0 but listed none. The implementer wrote that test anyway (see the diff).

## 5. Worktree and implementation

```text
~/shop $ pl worktree add add-discount
worktree ~\shop-wt\add-discount
branch add-discount from main (fd70b02d07de)
```

<sub>exit code 0</sub>

```text
~/shop $ pl put --worktree add-discount audit/01-add-discount audit/01-add-discount/brief_app_r1.md
round 1 for app in ~\shop-wt\add-discount
brief .packleader/run/brief_app_r1.md
prompt: Read .packleader/run/brief_app_r1.md and do exactly what it says. Never run a build, a test suite, a formatter or claude. Never touch any path outside this folder; relative paths only. Do not commit or push. The test bullets are test code you must write; a round that only describes its tests is failed. Write .packleader/run/report_app_r1.md before you stop.
```

<sub>exit code 0</sub>

`pl put` copies the judged brief into the worktree and prints the prompt that the implementer
agent will get. It refuses a brief that the judge did not pass, or that changed after it passed.

```text
~/shop $ pl implement audit/01-add-discount
job=j20261216-160330-implement
implementing round 1 of app; wait with: pl wait j20261216-160330-implement
```

<sub>exit code 0</sub>

```text
~/shop $ pl wait j20261216-160330-implement
DONE 16:04 rc=0
```

<sub>exit code 0, 61 s</sub>

## 6. Gate, verify, commit

```text
~/shop $ pl round audit/01-add-discount -m "Add a percent discount to Cart.total"
job=j20261216-160448-gate-test gate=test
wait with: pl wait j20261216-160448-gate-test
round: gates ok (1 gates)
verify app r1: 2 files, +25 -3
red-on-base: ok (rc 1)
verify: ok
commit: ok 4100f885cd76
round: ok 4100f885cd76
```

<sub>exit code 0, 13 s</sub>

One command ran three checks:

- `gates ok`: our test command ran on the result and exited with 0.
- `red-on-base: ok (rc 1)`: the round's test file ran on the base commit and **failed** there,
  with exit code 1. So the new tests do test the change.
- `commit: ok`: only then was the commit made, in the worktree, on the branch `add-discount`.

```text
~/shop $ pl policy show
auto_merge_when_clean: off
min_judge_score: 8
max_review_fix_rounds: 2
merged_card_state: REVIEW
stop_for:
- a database schema change or migration
- a database write
- a deploy (a merge is not a deploy)
- an unresolved Major finding in a high-risk domain
- a judge score under the minimum after 3 tries
- a test failure not proven pre-existing on the base
action: ask the owner before opening or merging an MR
```

<sub>exit code 0</sub>

The policy is off by default, so the session must ask before it opens or merges a pull request.

```text
~/shop-wt/add-discount $ git log --oneline -3
4100f88 Add a percent discount to Cart.total
fd70b02 Initial cart
```

<sub>exit code 0</sub>

```text
~/shop $ pl status
Done:
  j20261216-160310-judge-brief_app_r1-t1 DONE rc=0
  j20261216-160330-implement DONE rc=0
  j20261216-160331-implementer DONE rc=0
  j20261216-160448-gate-test DONE rc=0
Ongoing:
  none
Rounds:
  01-add-discount app r1 commit
```

<sub>exit code 0</sub>

## The result

```diff
diff --git a/shop/cart.py b/shop/cart.py
index 3e6cffa..4ce3441 100644
--- a/shop/cart.py
+++ b/shop/cart.py
@@ -15,6 +15,9 @@ class Cart:
             raise ValueError("qty must be at least 1")
         self.items.append((name, price, qty))
 
-    def total(self):
-        """Return the sum of price * qty over all items."""
-        return sum(price * qty for _, price, qty in self.items)
+    def total(self, discount=0):
+        """Return the sum of price * qty over all items, less `discount` percent."""
+        if discount < 0 or discount > 100:
+            raise ValueError("discount must be between 0 and 100")
+        subtotal = sum(price * qty for _, price, qty in self.items)
+        return subtotal * (100 - discount) / 100
diff --git a/tests/test_cart.py b/tests/test_cart.py
index 36b8271..5947644 100644
--- a/tests/test_cart.py
+++ b/tests/test_cart.py
@@ -17,6 +17,25 @@ class CartTest(unittest.TestCase):
         with self.assertRaises(ValueError):
             Cart().add("bad", -1)
 
+    def test_discount_applied(self):
+        cart = Cart()
+        cart.add("pen", 10, 2)
+        self.assertEqual(cart.total(discount=25), 15.0)
+
+    def test_discount_bounds(self):
+        cart = Cart()
+        cart.add("pen", 10)
+        self.assertEqual(cart.total(discount=0), 10.0)
+        self.assertEqual(cart.total(discount=100), 0.0)
+
+    def test_discount_out_of_range_rejected(self):
+        for bad in (-1, 101):
+            with self.assertRaises(ValueError):
+                Cart().total(discount=bad)
+
+    def test_empty_cart_valid_discount_is_zero(self):
+        self.assertEqual(Cart().total(discount=50), 0)
+
 
 if __name__ == "__main__":
     unittest.main()
```

## The brief

This is the version that the judge passed.

```markdown
# Brief add-discount, member app, round 1

Rules: the implementer may change only `shop/cart.py` and `tests/test_cart.py`; never commit, push or install.

## Decisions
- D1 `total(self, discount=0)` takes the discount as a percent number; the result is `subtotal * (100 - discount) / 100`.
- D2 A discount below 0 or above 100 raises `ValueError("discount must be between 0 and 100")`; 0 and 100 are valid.
- D3 The check runs before any sum is computed, so a bad discount raises even for an empty cart.

## Inventory
### Functions changed
- `Cart.total` at `shop/cart.py:18`, no callers outside tests (grep `total(` over `*.py`: 3 hits, 1 definition and 2 calls in `tests/test_cart.py`).
### Siblings
- `Cart.add` validates its own arguments with ValueError; it is not changed.
### Registration
- None: `Cart` is imported directly (`from shop.cart import Cart`), there is no registry.
### Edges
- `total()` with no argument must still return the plain sum (existing tests pin it).
- An empty cart with a valid discount returns 0.
### Harness
- Tests run with `python -m unittest discover -s tests` from the repo root.
### State readers
- None: `Cart.items` is read only inside `total`.
### Tests pinning today
- `tests/test_cart.py` `test_empty_total_is_zero` and `test_total_sums_price_times_qty` call `total()` with no argument.

## Do
1. In `shop/cart.py`, change `Cart.total` to `total(self, discount=0)`: raise ValueError for a discount outside 0 to 100, then return the sum times `(100 - discount) / 100`.
2. In `tests/test_cart.py`, add tests for a valid discount, the bounds 0 and 100, and values outside the range.

## Tests
- T1 (Do 1): `cart.add("pen", 10, 2)` then `cart.total(discount=25)` asserts `15.0`. Red on base: `total()` takes no `discount` argument, so it raises TypeError.
- T2 (Do 1): `cart.total(discount=100)` on a cart holding one `"pen"` at 10 asserts `0.0`. Red on base: TypeError.
- T3 (Do 2): `Cart().total(discount=-1)` and `Cart().total(discount=101)` each assert `ValueError`. Red on base: TypeError, not ValueError.
```

## The first attempt

We recorded this round twice. The first recording followed an earlier draft of the manual, and it
stopped three times before it produced a commit. Each stop changed the manual, and each is filed
as a defect against Packleader.

**1. No implementer role.** `pl init` writes the `[roles.implementer]` section only as a comment,
and `pl config check` still answered `ok`.

```text
~/shop $ pl implement audit/01-add-discount
packleader: error: roles.implementer is not set
```

**2. Windows line endings.** Git for Windows had checked the files out with CRLF line endings, so
every line of both files counted as changed.

```text
~/shop $ pl round audit/01-add-discount -m "Add percent discount to Cart.total"
job=j20261216-155245-gate-test gate=test
wait with: pl wait j20261216-155245-gate-test
round: gates ok (1 gates)
verify app r1: 2 files, +65 -42
FAIL shop/cart.py: added line ends with CR
FAIL tests/test_cart.py: added line ends with CR
red-on-base: skipped (static checks failed)
verify: fail
round: stopped at verify (rc 1)
```

We set `git config core.autocrlf false`, and the agent wrote the change again in a second round.

**3. No test command.** The red run needs `test_cmd`, and nothing had asked for it before.

```text
~/shop $ pl round audit/01-add-discount -m "Add percent discount to Cart.total"
job=j20261216-155446-gate-test gate=test
wait with: pl wait j20261216-155446-gate-test
round: gates ok (1 gates)
verify app r2: 2 files, +26 -3
FAIL test_cmd missing for member app
red-on-base: FAIL test_cmd missing for member app
verify: fail
round: stopped at verify (rc 1)
```

With `test_cmd` added, the same round passed. In all three cases the tool stopped and committed
nothing, which is what it is for. But a new user should not meet them at all, and in 0.0.21 the
error messages do not say how to fix them. Until that is fixed in the tool, the
[manual](https://github.com/mohammedsaif1990/packleader/blob/main/docs/manual.md#set-up-a-project)
names all three.

## The same kind of task in a Claude Code session

The first animation in the README is a second recording, made on 2026-12-17 with `pl` 0.0.21 and
Claude Code 2.1.348 (model `claude-sonnet-5-5`, permission mode `acceptEdits`) on a fresh copy of
the same toy repository. The user wrote one sentence:

```text
Use Packleader to add an optional percent discount to Cart.total(). A discount outside 0 to 100
raises ValueError. Add tests.
```

The session ran 169 seconds in total and ended with a commit on a branch that was not pushed. The
agent made the worktree and the audit folder, wrote the plan, the source and the brief, had the
brief judged, had the change written and ran `pl round`. Its first brief failed the pre-judge gate
because one step had no test, and it fixed that and ran the judge again.

What the animation leaves out: reads of files and `--help` pages, and calls that the permission
mode blocked, are shown as one grey line each. The status footer that the working rules ask for after
every step is cut to its first paragraph, except in the last message. Command output is cut to four
lines. The text of the agent's messages is not changed, except that the markdown marks (`**` and
backticks) are not drawn and the folder of the toy repository is removed from paths.

An earlier recording of this session on Windows stopped at `pl verify` because the toy repository
had been copied with CRLF line endings, so the implementer's CRLF lines were rejected; that run is not
shown. It is the same problem as case 2 in [the first attempt](#the-first-attempt).

