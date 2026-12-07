# Plan: four small lock and catalogue fixes (s3func + envlib) — draft 2, after review `lock-fixes-plan-1`

*Status (2026-12-07): **done.** Implemented as below, code-reviewed (`lock-fixes-code-1`, Sonnet), and released as
s3func 0.11.0 and envlib 0.3.0 on 2026-12-07. Where the code departs from this plan is in "Outcome" at the end;
the four tracker items are closed in `OPEN_WORK_DONE.md`.*

## Core

**Purpose (from memory):** close four backlog items that each let a lock or a catalogue entry go wrong silently,
with a test each that fails on today's code.

1. **s3func: release and break remove every version of a ticket.** A ticket PUT stored twice (lost response or a
   retried 5xx; urllib3 re-sends PUTs) leaves an older version that becomes current after release or break: a half
   ticket with no owner. Fix: **release deletes the known version ids plus the bare keys** in one call, falling back
   to the known ids alone if version resolution raises; **the break paths delete every version the listing already
   returned** (no extra LIST). Also fix the deprecated B2-native session's purge (two lines).
2. **s3func: refuse `settle_delay` unless `>= 1.0`** (NaN refused too). Whole-second stamps allow a double hold
   below 1 s. Docs: 1.0 covers stamp granularity, not clock skew; drop the 0.5 example.
3. **envlib: `deregister(delete_data=True)` takes the dataset's write lock first,** then opens the catalogue and
   re-checks the entry and the shared-target guard under the catalogue lock. Timeout is a parameter; the refusal
   names the blocking tickets.
4. **envlib: refuse a write that re-points an existing entry** to another `(endpoint_url, bucket, db_key)` (endpoint
   normalised), in `publish`, `register` and `register_from`, unless `repoint=True`. Checked before anything is
   written, and again under the catalogue lock.

**Top risks:** (1) and (2) change behaviour every s3func user sees (one more LIST per release; a new refusal), so
the release is a minor bump with a breaking-change note. (4) could refuse a real writer: a read-only control checks
all 53 live entries first. Past in-place moves (ECan 2026-07-23, ESA-SST 2026-07-28) would now need `repoint=True`.

**Evidence before the plan (ran or read this session):**
- Outside anchor, read: round `lock-lease-plan-1`, Fable, §4 (`~/git/ai-review-harness/results/lock-lease-plan-1/
  claude-claude-fable-5-2.md`): the duplicated-PUT orphan on s3func 0.9.6 + moto. Reproduced on 0.10.0 by both arms
  of this round, including a retried-5xx route.
- Second anchor, read: toolkit 0.11.2 `_assert_not_repointed` (`envlib_ingest_base/runner.py:811`), `(bucket,
  db_key)`; envlib's own shared-target guard (`envlib/catalogue.py:1427`), `(endpoint_url, bucket, db_key)` — the
  identity this plan adopts (Mike, 2026-12-07).
- Data, ran: 35 commons + 18 restricted entries; every one has `bucket`, `db_key` and an `endpoint_url`
  (`https://s3.us-west-000.backblazeb2.com` for `envlib` and `ecmwf-data`, `…us-west-002…` for the rest).
- Accepted unverified: that B2 makes the previous version current when the newest is deleted (moto does). Optional
  live check in Verification.

## Step 1 — s3func (0.11.0)

Files: `s3func/locking.py`, `s3func/b2.py`, `docs/locking.md`, `CHANGELOG.md`, `s3func/__init__.py`, tests.

- **Release** (`release_lock`, used by `release()`, the finalizer and the failed-PUT cleanup): keep `_version_ids`.
  Build one list of dicts: for each seq, `{'key', 'version_id'}` when the id is known, plus the bare `{'key'}`;
  `delete_objects` already dedups final entries (`s3.py:635–643`). If that call raises during version resolution,
  retry with the known-id entries alone, then re-raise. A bare key the listing misses still has its explicit id.
- **Break paths:** `_list_objects` today drops non-latest versions (`locking.py:364`). Keep the election on latest
  versions only, but carry every listed version of each ticket into its `records`, so `_break_expired_blockers`
  and `break_other_locks` delete all of them by id. `break_other_locks` keeps returning the records it listed.
- Always pass dicts to `delete_objects` (duck-typed sessions such as `test_lock_model.py`'s `FakeSession` index
  `d['key']`).
- **B2-native session** (deprecated `B2Lock`, still registered): `b2.py:597` uses the key as the file id
  (`version_id = resp_meta['key']`) — use the record's version id; `b2.py:670` never reads the futures — re-raise
  the first failure.
- **`settle_delay`:** `init_lock` raises `ValueError` unless `settle_delay >= 1.0`, naming whole-second stamps.
  Default stays 1.0 (Mike). `docs/locking.md`: drop the 0.5 example; say 1.0 covers stamp granularity only, not
  clock skew; correct "a violation now needs two independently stale listings", which is wrong below 1 s. Changelog
  marks it breaking. `FakeLock`'s default 0.0 → 1.0 (cosmetic: its sleep is patched out).
- `test_lock_requests.py`: update the counts deliberately (release becomes LIST + DELETE; break-on-expiry adds the
  delete of every version), fixing the first failing test first because a leaked finalizer cascades.

Tests, each run against 0.10.0 first and required to fail there (or, for the regression guards, to fail against the
draft-1 bare-key variant):
- duplicated ticket PUT (moto versioned bucket, seq-0 and seq-1 each): nothing left after `release()`, a second
  lock acquires at once;
- release under a lagging listing (listing empty during release): nothing left — fails against bare-only;
- failed-PUT cleanup under a lagging listing: nothing left — fails against bare-only;
- listing raises during release: the known versions are still deleted;
- each break path with a two-version ticket: nothing left, the breaker acquires;
- B2-native purge (stubbed network): the request carries the version id, and a failed delete raises;
- `settle_delay` 0.5 and NaN refused, 1.0 accepted.

Mutants (copies, `PYTHONDONTWRITEBYTECODE=1`): release bare-only; release ids-only; no fallback; break path A keeps
latest only; break path B keeps latest only; B2 id bug restored; B2 futures not read; `>= 1.0` → `> 1.0`; validation
removed. Each must fail a test.

## Step 2 — envlib (0.3.0)

Files: `envlib/catalogue.py`, `CHANGELOG.md`, `envlib/__init__.py`, the docs page for deregister and publish, tests
(the moto server of `test_licence_policy.py`).

- **Identity:** one helper, `_remote_identity(conn) -> (endpoint, bucket, db_key)`, with the endpoint normalised
  (lowercased scheme and host, trailing slash stripped). Used by the new check and by deregister's shared-target
  guard, so the two cannot drift. A stored entry missing `bucket` or `db_key` is not comparable: allowed, with a
  warning.
- **Re-point:** `repoint=False` on `publish`, `register` and `register_from`.
  - Early: in `publish` after the policy check and before `push()`; in `register` and `register_from` before
    anything is written. Refuse if the target lists this id at another identity.
  - Authoritative: the same comparison in `_upsert_entry` under the catalogue lock, placed after the dataset-type
    check.
  - `repoint=True` moves the entry and logs the old identity (the old remote is left in place, for its owner to
    retract).
- **Deregister:** for `delete_data=True`, look the entry up first (a read), open the member session, `create_lock()`,
  `acquire(timeout=lock_timeout)` (new keyword, default 120 s). On a timeout, refuse and name the blocking tickets
  (`other_locks()`), with `break_other_locks` as the remedy for a crashed writer. Holding the member lock, open the
  catalogue for write, re-run the entry lookup and the shared-target guard, `delete_remote()`, remove the entry,
  push; release the member lock in `finally`. The catalogue lock is then held only for the delete, as today.
- Existing tests: the two licence tests that share one id across db_keys get a distinct `version=`; the forecast
  test passes once the check sits after the type check.

Tests:
- a same-id publish to another db_key refuses, and the new remote stays empty; with `repoint=True` it moves and the
  log names the old identity;
- a bucket-only change refuses; an endpoint change refuses; an endpoint differing only by case or trailing slash
  passes; a `db_url`-only change passes;
- `register` and `register_from` into a target listing the id elsewhere refuse; with `repoint=True` they pass;
- the authoritative check alone (early check stubbed) refuses, without asserting that nothing was pushed;
- an entry without `bucket`/`db_key` is allowed with a warning;
- deregister refuses while another session holds the member lock (no 0.01 s settle fixture, or the holder's ticket
  aged past 1 s, so the ids cannot tie), and the refusal names the ticket; succeeds once free; a spy shows the
  member lock released; an unrelated publish is not stalled while deregister waits.

Mutants: drop the early check; drop the authoritative check; identity without endpoint; identity without
normalisation; compare `db_url` too; `register_from` without the check; deregister without the acquire; without the
release (killed by the spy); catalogue opened before the member lock (killed by the no-stall test).

**Production control (read-only, before release):** a script reads all 53 live entries and, for each writer family
(ECan raw 3, ECan QC 2, ESA-SST 1, WRF-3k 12, GDC 6, FENZ 11, restricted 18), compares the identity its config
would send with the stored one, normalised. All must match. Saved under `envlib-ingest-base/planning/`.

## Step 3 — release and rollout (Mike publishes)

- I stage both version bumps and changelogs. Mike publishes s3func, then envlib. I verify each by PyPI presence and
  diff each wheel against git.
- Downstream suite: ebooklet's full suite (with its live config, on Mike's machine) against s3func 0.11.0.
- `uv lock --upgrade-package s3func --upgrade-package envlib` in every repo that pins the stack. No floor needs
  raising for the API; the fixes reach production through rebuilds.
- Production: one base-image rebuild for this and "Rebuild the ingest images on envlib 0.2.0" together, then the
  `-ecan-env` raw image, then `-gdc`, `-fenz` and `-fenz-restricted` at their next image bump.
- Tracker: close "`release()` deletes only the last-written version…", "The docs' `settle_delay=0.5` example…",
  "`deregister(delete_data=True)` deletes the member remote without a lock" and "envlib: refuse a catalogue entry
  re-pointed to another remote" once the releases are on PyPI.

## Out of scope (named, with why)

- ebooklet's writability probe deletes by one version id: a duplicate leaves a 1-byte object inside the dataset's
  namespace; it blocks nothing, and `delete_remote` sweeps it.
- A late first PUT that lands after release: no client-side delete can pre-empt it (Sonnet, reasoned).
- A `settle_delay` margin for clock skew (Mike: keep 1.0; documented instead).
- The larger lock items ("Lease the commons catalogue", "Other scheduled writers declare lock leases", "Release
  locks on SIGTERM").

## Verification

- Each new test fails on today's code (or on the draft-1 variant, for the regression guards), then passes; every
  mutant fails a test.
- Full suites of s3func, envlib, the toolkit and the docs examples pass; runtime before and after (baselines from
  the arms: s3func ~20–26 s, envlib ~37 s), any new test over ~1 s named; `lock_timeout` patched short in tests.
- The production control: every writer's identity matches its entry.
- Optional, needs Mike's go (a live write to a scratch prefix): on B2, PUT one key twice, delete the newest version,
  list.
- Not verifiable before deployment: a real lost response or a real lagging listing on B2.

## Review record

- **Plan review `lock-fixes-plan-1`** (Fable + Sonnet, 2026-12-07; reports in `~/git/ai-review-harness/results/
  lock-fixes-plan-1/`). Changes from draft 1, by finding: release union + fallback (both arms, executed); break paths
  delete listed versions; B2-native purge fixed (Sonnet, read-verified); `register_from` gets `repoint=` and three
  existing tests are adjusted (both, executed); entries missing fields allowed (Sonnet; refuted for live data, kept
  for the code path); deregister takes the member lock first (both); identity `(endpoint_url, bucket, db_key)`
  normalised (Mike); NaN-proof refusal and docs corrections (both); tests and mutants rewritten so each can fail.
- **Code review, later:** trigger 3 plus lock concurrency; to propose as its own ask (arms per Mike).

## Outcome (2026-12-07)

- **Code review `lock-fixes-code-1`:** Sonnet only (Mike dropped Fable for allocation); report in
  `~/git/ai-review-harness/results/lock-fixes-code-1/`. No re-review after the fixes (Mike, allocation).
- **Where the shipped code departs from this plan:**
  - Release deletes the known version ids FIRST, then purges every listed version (Step 1 said one call with both).
    One call let an interrupt during the version lookup leave the whole ticket (finding 3). A failed lookup is
    logged when the known ids were deleted, raised when there were none (unversioned providers).
  - Non-current versions are body-checked only if they are tickets: a hidden old version of a foreign object no
    longer makes `acquire` raise (finding 4).
  - The B2-native purge also matches the exact key, deletes each version once, and counts `file_not_present` as
    deleted (finding 7).
  - envlib: a key this client's cache holds as an unpushed write is compared, and targeted by a retraction, through
    the catalogue's own entry (finding 2); `lock_timeout` must be a positive number (finding 5); the refusal gives
    each ticket's age and the exact `break_other_locks(timestamp=...)` call (finding 8); default ports are
    normalised; `_read_policy` became `_read_target`.
  - **Finding 1 is documented, not guarded (Mike):** a retraction during a two-session producer update can let the
    publish recreate the dataset from a partial working cache. The rule "stop the dataset's producers before
    retracting" is in envlib's docs and changelog; the guard is the backlog item "publish should refuse to recreate
    a remote from a cache that came from it".
  - **Finding 6 accepted (Mike):** the production control (`readonly-checks-2026-12-07/repoint_control.py`) checks
    the endpoint exactly and the key only weakly; its docstring says so. ECan's three raw datasets were checked by hand.
- **Tests:** s3func 216 and envlib 345 passed with live tests, ebooklet 359 and the toolkit 589 on the new code; 17 of
  17 s3func and 21 of 21 envlib mutants killed. Logs: `~/data/lock-fixes-2026-12-07/`.
- **Released 2026-12-07** (PyPI 01:12 and 01:13 UTC; each wheel's package equals the working tree). Every stack lock
  was refreshed to them the same day. Production takes them at the next image rebuild: no special redeploy (Mike), only
  ECan's raw image is due (`OPEN_WORK.md`, "Rebuild the ingest images on envlib 0.2.0, so producers enforce the
  commons licence policy").
