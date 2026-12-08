# Newark Briefing Desk

This page preserves the first draft-only slice and its dated checks. The later
[checked-release guide](checked-release.md) documents the requested review and
publication extension and its separately verified status.

This is the first group-project feature requested by Derrick: choose an imported
meeting and turn its saved evidence into a private, editable briefing draft.
AI assists the implementation and checks. This feature does not establish Juan's
own implementation or review contribution.

## Meeting collection and presentation · December 8, 2026

Open **Briefing desk** to browse saved council records and published briefings.
The featured card links directly to a meeting profile. Signed-in users can
select **Draft from this meeting** to open the form with that meeting selected.
**Your briefings** lists owned drafts and assigned reviews. The public list and
the editor use the same site navigation and device-aware palette as the dashboard.
Heading, chat and card transitions follow the device's reduced-motion setting.

## Original draft workflow

1. Open [Briefing desk](https://civic.lwdgyasteri.com/briefings) and sign in with
   your own Civic account. A GitHub account does not also sign you into Civic.
2. Choose an imported meeting. The collection is a selected snapshot, not a
   complete or live council calendar.
3. Choose **Source-based draft** to copy the saved passages without a model call,
   or explicitly choose **AI-assisted draft** when the provider is enabled.
   AI receives the selected public source passages, not private draft edits.
4. Optionally enter a teammate's existing Civic username to share read access.
   Leaving this empty keeps the draft accessible to its author only.
5. Create the briefing, check its statements against the saved source passages,
   edit the title and text, and save the draft.

The author can change or remove the reviewer on save. The assigned reviewer can
read the draft and its sources, but cannot edit it. Approval, review decisions
and public briefing publication are later work; a saved draft is not approved.

## Evidence and storage

The selection uses the chosen meeting's first passage and up to four passages
from agenda records linked by the same official event ID. It does not substitute
similar words or dates for that relationship. The interface discloses the
bounded selection; it is not a complete agenda or a record of votes.

Each draft retains the exact public passages used, their source links, chunk
IDs, source/content hashes, versions and retrieval dates. Later imports do not
silently rewrite this evidence. A source-change warning marks passages that no
longer match the current corpus. Editing the draft does not create new source
evidence or validate the new wording.

`briefings.sqlite3` lives in the existing private runtime volume beside the
account database. It is separate from `civic.sqlite3`, public FTS search and
the vector index. Author/reviewer IDs and draft text never enter the public
RAG corpus. No private database or credentials belong in Git.

## Server behavior

- `GET /briefings`: public meeting choices; signed-in visitors also see their
  own and explicitly shared drafts.
- `POST /briefings`: authenticated, CSRF-protected creation; completed form
  replay returns the existing draft without another model call.
- `GET /briefings/{id}`: author and assigned reviewer only.
- `POST /briefings/{id}`: author-only, CSRF-protected editing with a revision
  check so an older editor cannot silently overwrite newer changes.

New public signups receive no draft access from their role alone. The existing
short-lived, revocable session cookie and current account checks apply. Source
and edited text are rendered as escaped plain text under Civic's existing CSP.

AI assistance reuses the existing bounded structured-answer provider, validates
citations against the selected passages, checks that evidence stayed current,
and shares the chatbot's request and concurrency ceilings. It makes no embedding
or source-import call. The source-based option is deterministic evidence copying;
it is not a human-authored baseline or an AI-generated summary. Availability of
two methods does not demonstrate that either produces better briefings.

## Work and verification

[Issue #11](https://github.com/Y-Just-Y/my-app-studio/issues/11) tracks this slice
on `codex/newark-briefing-desk`. The normal full check passed November 30, 2026
Eastern with `PYTHONTZPATH=`: Black, Pylint, 290 unit/integration tests,
18 cumulative APP-003 contracts and four real Chromium journeys (312 total).
Twenty focused briefing tests use a mocked provider and reject accidental model
or embedding calls. The Chromium journey creates and edits a cited draft, reloads
it, checks desktop/390px layout, allows the assigned reviewer to read it and
denies another member access.

A separate AI browser inspection used disposable local accounts and public
record copies. Saved edits survived a process restart; a simulated source change
raised a warning while retaining the original draft and source packet. These
are AI checks, not Juan's feedback or a measured manual/AI comparison. Historical
November 10/17 RAG and portfolio checks remain separate evidence.

### Hosted result · November 30, 2026 Eastern

[Draft PR #12](https://github.com/Y-Just-Y/my-app-studio/pull/12) contains source
revision `574fc35`. Its [Linux and Windows CI](https://github.com/Y-Just-Y/my-app-studio/actions/runs/46569865034)
passed before the app-only update at 10:43 p.m. Eastern. The live page and
stylesheet return HTTPS 200 on the existing Civic host.

A disposable-account HTTPS journey created and edited a source draft, enforced
the owner/reviewer boundary, rejected bad CSRF and returned the same draft on
completed form replay. One actual `gpt-5-mini` generation created a draft using
meeting `302235` version1 and agenda records `517769`/`517770` version2. Its listed
schedule and towing/impound and salary summaries matched the saved passages,
with occurrence and final passage explicitly left unproven. This is one
AI-inspected example, not a general accuracy or quality result.

Both draft types, the saved edit and the existing owner session survived an
ordinary live app restart. Temporary test accounts, sessions and drafts were
removed afterward. Four private SQLite backups were restored from the archive
into separate files and passed integrity and table-fingerprint checks. Prior
account user rows, civic source versions and vector bytes were preserved.
The proxy, timer and existing portfolio stayed in place. Vector coverage remains
11/17; this slice makes no embedding refresh. The live check used one generation,
no embeddings and no automatic retries; exact dollar cost was not measured.

See the [local check receipt](checks/newark-briefing-local-2026-11-30.json) and
[hosted check receipt](checks/newark-briefing-hosted-2026-11-30.json). The PR remains
unmerged. These checks do not establish a real teammate review or Canvas submission.

Juan's Civic account assignment, his own build/test work, a real cross-review,
the planned manual/AI experiment, approval/publication and each teammate's
Group Build Canvas entry remain separate tasks.
