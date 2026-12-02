# Checked release: portfolio, RAG and the shared briefing workflow

This is the December 1, 2026 engineering record for
[issue #17](https://github.com/Y-Just-Y/my-app-studio/issues/17), branch
`codex/civic-checked-release`. Derrick requested the remaining Review 3 work.
Implementation, research and technical checking are AI-assisted. This record
does not invent Juan's work, a human review, learner explanations or a submission.

## Current requirements

Canvas was read directly on December 1. The individual
[Checked Release box](https://njit.instructure.com/courses/70733/assignments/769192)
is due **December 3 at 1 p.m. Eastern** and collects two headings in one entry:
**1. Portfolio + career research** and **2. RAG app + technical research**.
The group [Checked Release box](https://njit.instructure.com/courses/70733/assignments/769193)
is due **December 11 at 11:59 p.m. Eastern**. Each teammate submits the shared
record link and their own contribution line. The in-class group demo is on
December 8 or 10 and must be complete by December 10 at 2:20 p.m.
These current Canvas dates supersede earlier milestone dates in historical records.

The portfolio needs reachable individual/group cases, projects, evidence and
contact links, plus recorded keyboard/phone checks. The RAG evidence needs
supported and unsupported questions, usable citations, repeated import,
permissions, persistent data, the selected version and setup. The group needs
an integrated source-to-output path, invalid/repeated-input checks, storage and
permission boundaries, actual limits, and each member's work and cross-checks.
The official [portfolio](https://github.com/kaw393939/is373-studio/blob/main/docs/projects/portfolio.md),
[individual RAG](https://github.com/kaw393939/is373-studio/blob/main/docs/projects/individual.md)
and [group](https://github.com/kaw393939/is373-studio/blob/main/docs/projects/group.md)
briefs supply the broader product/research context. Real peer improvement and
retesting remain distinct from automated engineering checks.

## The working paths

- [Portfolio](https://derrickparker.lwdgyasteri.com/): role direction, existing
  ASTERI case, a separate Newark RAG case and a shared Briefing Desk case.
- [Ask Newark](https://civic.lwdgyasteri.com/ask): free source search by default;
  explicit signed-in AI answers use bounded public evidence and source citations.
- [Briefing desk](https://civic.lwdgyasteri.com/briefings): select an imported
  meeting, copy source excerpts or explicitly choose an AI-assisted draft,
  edit privately, request review and publish an approved revision.
- [Published briefings](https://civic.lwdgyasteri.com/briefings/published): public
  approved snapshots with evidence links. An empty list is honest when no team
  publication is available. Technical test publications are withdrawn/removed
  after testing and do not stand in for a real teammate review.

### Review and publication

The owner assigns a different existing Civic account and sends the current
revision for review. The assigned reviewer compares the prose with the saved
passages and can request changes or approve it. The owner must separately choose
to publish and acknowledge that the title, body and public source packet become
public. Page visits, review and publication make no model requests.

Every transition checks the submitted revision. Approval belongs to that
revision and source packet. A later edit or reassignment withdraws the active
publication and resets approval. A changed source blocks approval/publication
and prompts a new draft from current evidence; the old packet is not silently
rewritten. An owner can withdraw a publication explicitly. Source freshness
checks on public snapshots retain visible uncertainty if the evidence changes.

| Visitor | Allowed |
| --- | --- |
| Signed out | Meeting choices, free source search and active public publications |
| Draft owner | Read/edit their draft; assign a reviewer; submit; explicitly publish an approved revision; withdraw |
| Assigned different reviewer | Read that draft/sources; approve or request changes while it is in review |
| Unrelated member or administrator | No access to that private draft, review notes or workflow actions |

Separate account IDs are an application authorization boundary, not proof that
two independent people checked a claim. Automated fixtures use disposable
accounts and are labeled technical checks. Actual Derrick/Juan review and
contribution evidence must come from them.

### Storage and source trace

The existing four private SQLite files remain in the same runtime volume.
Accounts/sessions, public sources/vectors, web usage accounting and private
briefings remain separate. Two additive tables in `briefings.sqlite3` hold the
workflow and immutable publication snapshots. Existing draft columns, private
source packets and usage charges are retained.

A draft contains one meeting passage and up to four selected linked agenda
passages sharing the official event ID. It retains URLs, IDs, content/source
hashes, versions and fetch times. This is selected metadata, not full minutes,
all attachments, votes or proof of adoption. Public snapshots omit account IDs,
private draft IDs, usernames and private review notes. Draft prose never enters
the RAG corpus or a later model prompt. Publication does not import or re-embed.

Model access remains the separately guarded Newark-only path described in the
[assistant guide](civic-assistant.md). Its sign-in, CSRF, UUID replay protection,
daily/pilot token accounting, read-only tools and no-automatic-retry policy stay
in force. Review/publication cannot reset a budget or change a role.

## Run the same application

Use the release source revision recorded in the check receipts; a branch name
can advance. In a fresh directory:

```sh
git clone git@github.com:Y-Just-Y/my-app-studio.git
cd my-app-studio
git switch codex/civic-checked-release
python3 studio.py setup
./.venv/bin/python civic_import.py --as-of 2026-12-01 --limit 5
python3 studio.py run --plain
```

Open the printed loopback URL. `/portfolio` shows the portfolio, `/ask` shows
source search, and `/briefings` shows the shared workflow. Use separate local
test accounts for owner and reviewer; keep passwords private. A source-based
draft/review/publication requires no model key. Repeat the same dated import
to inspect its actual inserted/updated/unchanged counts. If upstream content
changes, record the new version rather than expecting it to be unchanged.

For optional paid AI, use the private setup and explicit embedding instructions
in [README](../README.md). Do not paste keys into chat or source control.
Local setup does not include the production accounts, drafts, Census credential
or private backup. The fixed-source dashboard worker and separate-host operation
are documented in [deployment](../deploy/civic/README.md) and
[public-data setup](../deploy/civic/live-data/README.md).

## Verification and submission status

The normal full check passed Black/Pylint, **638 unit/integration cases,
18 cumulative APP-003 contracts and 14 actual Chromium journeys (670 total)**.
Thirty-four new workflow regressions cover authorization, revision/source races,
confirmations, privacy, stale sources and withdrawal; six route cases and two
new browser journeys cover the portfolio. One new browser journey runs the
review/publication path with isolated accounts and no provider calls. A root
review found that stale evidence hid the request-changes form; that was fixed
and the direct/rendered regression passed. The new case was manually inspected
at 390px with 16px paragraphs and no horizontal overflow.

The functional source `2c7399a424319be371cc4dc9b2dfe1bc8c6a3fc1` passed
[Linux and Windows CI](https://github.com/Y-Just-Y/my-app-studio/actions/runs/46609903647):
670 on Linux, 668 plus two OS-dependent symlink skips on Windows.
[Local checks](checks/checked-release-local-2026-12-01.json) and the
[curated hosted receipt](checks/checked-release-hosted-2026-12-01.json) distinguish
fixture checks from actual provider, official-API and persistence operations.

### Actual hosted trial · December 1, 11:28–11:29 p.m. Eastern

A supported November 5 meeting question used a real query embedding and cited
`newark-meeting-302232-v1-001`: scheduled 12:30 p.m., America/New_York, Council
Chamber, with the schedule/occurrence distinction retained. Expected source
version/hash were frozen before the trial and matched. The approved-2026-budget
question returned insufficient evidence without citations or provider usage.
The introduced document does not prove an adopted budget total.

Source-excerpt and actual AI drafts shared the same frozen December 2 meeting
302237 v1 and agenda items 518035/518036 v1. Their actual bodies and three
passages are in the receipt. The excerpt presentation was 1,733 Unicode
characters/249 whitespace-delimited words, and AI output 1,372/208. AI inspection
found the date, 12:30 p.m./Council Chamber schedule, two ordinance topics,
first-reading statuses and partial-record limits consistent with the packet;
all three allowed citations were retained. This is a bounded alternative
presentation example, not a human-authored baseline, human review, general model
quality claim or productivity measurement. The originally proposed manual/AI
experiment remains unfinished.

The actual HTTPS trial exercised request changes, edit/resubmit, stale-note
conflict (409), approval, explicit publication and anonymous sanitized read.
An edit withdrew the old copy (404), publication without renewed approval was
blocked (409), a new review produced a new public ID, and explicit withdrawal
made both copies unavailable. Unrelated-admin read/review and self-review were
404, invalid CSRF 403 and an unknown action 422. Workflow transitions added no
paid usage. Disposable accounts, sessions, drafts and publications were removed;
actual charges were retained. These automated identities are not Juan.

The supported answer plus AI briefing used two paid operations, three Responses
calls and one query embedding: 5,211 input + 1,040 output = 6,251 accounted tokens,
all settled, no automatic retries. Exact dollar cost was not measured.

### Actual official repeat import and recovery

Two separately fetched imports of meeting 302235 and agenda items 517769/517770
at the dated December 1 scope each returned **0 inserted / 0 updated /
3 unchanged**. Unaffected sources/chunks, actual vector bytes/mappings and all
private tables stayed unchanged. Both logical and raw response hashes matched.
Coverage was 19 sources, 20 passages and 11 compatible 1,536-dimensional vectors.
No model/embedding call was made by the import proof. Upstream changes can make
a later import differ; these are two actual observed passes.

The initial instrumentation attempt completed an import but its validator
failed before saving counters: one truncated title ended in a space and the
helper compared untrimmed text against the store's correctly stripped title.
Only allowed fetch metadata changed. The helper was corrected, then the two
measured official imports were rerun. The earlier missing counters were not
reconstructed; this was a proof-helper defect, not evidence of corrupted data.

An ordinary app-only restart preserved every table fingerprint across all four
databases, including users/admin, drafts, source versions, vector bytes, charged
usage and circuit state. A separate network-disabled restore matched every
archived table. Caddy, Compose, both private environments and both timers stayed
unchanged. The original activation was additive (two new empty workflow tables);
later live tests and recovery used their actual current contents. Twelve public
app/source URLs returned HTTPS 200. All five cached dashboard feed statuses were
`ok` at that observation; the earlier weather TLS timeout remains a historical
stale episode, not a permanent current failure.

### Returning-browser cache finding

A later actual production browser reused the old unversioned portfolio stylesheet:
paragraphs were 14.24px (one 12.8px), while a fresh HTTP read matched the new
16px CSS. This exposed a real returning-visitor issue. The follow-up uses
content-SHA256 URLs for trusted local CSS/scripts/images, recalculated per render
so same-path/same-mtime content changes also receive a new URL. Its two regressions
check changed bytes and actual rendered asset responses. Full local checks passed
640 unit/integration + 18 contracts + 14 real Chromium journeys (672), Black and
Pylint. Source `b20a8b7cbfac92db13e4e2f43d276ca14b7011a5` passed
[Linux/Windows CI](https://github.com/Y-Just-Y/my-app-studio/actions/runs/46812611709):
672 and 670 plus two OS-specific skips respectively. The same returning production browser,
without a cache purge, then loaded the content-hashed stylesheet: all six group
and seven RAG body paragraphs were 16px, with no page overflow at 949px/390px.
The preserved ASTERI case also fit both widths; keyboard navigation reached the
approved email link without activating it. The asset-only activation preserved
every table set and row fingerprint across all four databases with zero SQL
migrations, proxy/env/timer changes or paid model calls. The exact source, image,
archive, activation and browser measurements are in the hosted receipt. The
functional provider/import/restart/restore results remain pinned to `2c7399a`;
this asset-only follow-up is pinned to `b20a8b7`.

The current public contact is the explicitly approved NJIT email dfp@njit.edu
alongside the existing GitHub profile. The approved introduction and ASTERI case
text remain intact. The shared record still needs each teammate's actual
implementation/contribution and human cross-check, a real reviewed team
publication and the in-class demo. Real peer improvement/retesting remains
separate from technical fixture results.

Prepare Canvas entries only from the verified public records. Do not include
the private career reflection, credentials, raw sessions or test identities in
public release evidence. This engineering record does not establish a grade,
human peer approval, merge or a submitted Canvas attempt.
