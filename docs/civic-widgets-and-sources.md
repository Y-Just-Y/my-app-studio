# Personal dashboard, source readers and meeting recordings

This December 2, 2026 extension is AI-assisted engineering requested by Derrick.
It continues [issue #19](https://github.com/Y-Just-Y/my-app-studio/issues/19) on
`codex/civic-widgets-and-sources`. It does not change the already submitted
Individual Review 3 entry or supply Juan's contribution/cross-review evidence.
Verification receipts below distinguish implementation from hosted results.
[PR #20](https://github.com/Y-Just-Y/my-app-studio/pull/20) remains a draft for review.

## Use the interface

1. Open [Civic](https://civic.lwdgyasteri.com/) and choose **Ask Newark** in the
   lower corner. Press **Enter** to send; **Shift+Enter** starts a new line.
   **Full view** opens the same chat on its own page. Escape or
   **Close** closes the widget; conversations clear when leaving the page.
2. **Answer from saved records · free** is the default. Try “When and where is
   the next council meeting?”, “What is Newark's population?” or “What is the
   introduced Newark budget for 2026?” These requests do not call a model.
   Unsupported questions keep an evidence gap rather than inventing an answer.
3. The strongest source is visible first. **Show N more sources** reveals the
   other candidates. Select a source title for a readable internal source page;
   **Official source** and each reader's prominent original link reach the publisher.
4. Sign in, select **Customize dashboard**, then use **Up**, **Down**, **Width**
   and **Hide**. Choose **Save layout** or **Cancel changes**. **Dashboard settings**
   lists every section, including hidden ones; select its Show checkbox to restore
   it, or choose **Reset to defaults**. Changes belong to your account.
5. Open a meeting's source page for its profile: schedule/location, an overview,
   selected agenda topics and their file numbers/types/reported statuses,
   available agenda/minutes documents, recording and **Create briefing**.
   That action preselects the meeting; it does not create a draft or charge AI.
6. **Load official player** loads the publisher's recording only when requested.
   **Unload player** removes it and stops playback. The original player and
   archive links also work without JavaScript. Autoplay is disabled.

Widths are Standard or Wide, not arbitrary pixel dimensions. At narrow phone
widths every visible section fills one column. Ordering uses accessible buttons,
not a drag gesture. Anonymous visitors always receive the default layout.

## Free answers and optional AI

`app/civic_free_answers.py` uses a finite set of date/metric rules and templates
over the saved council, reviewed introduced-budget and cached Census/weather
fields. It is deterministic code, not a locally hosted language model. Unknown
line items, years, locations or unsupported measures decline. Topical source
matches can return bounded copied sentences, labeled as a related excerpt rather
than a verified direct answer. Direct field answers identify their provenance as
**From saved records · no AI call**. Meeting listing text does not prove that the
meeting occurred or that any item passed. Census units, release years, margins of
error and population universes remain attached; a missing value is not zero.
Weather keeps its model time, forecast date and stale/check-failure warning.

The existing free-search abuse limit remains. Free requests do not consume the
paid AI ledger, use an embedding, trigger upstream refreshes or read private
accounts/drafts. Paid **AI answer with citations** and meeting **Summarize** remain
explicit signed-in actions with existing CSRF, bounded evidence, token reservation,
UUID replay protection and daily/pilot limits. See [AI safeguards](civic-assistant.md).
Showing a source does not prove every generated statement is entailed by it.

## Source readers and version gaps

`app/civic_sources.py` and `app/features/sources.py` serve these read-only routes:

- `/sources/records/{source_id}?version=N&chunk=chunk_id`
- `/sources/feeds/{treasury|world_debt|census|weather|council}?reference=chunk_id`
- `/meetings/{source_id}` for meeting profiles.

Unknown records return 404. Invalid, duplicate or extra citation parameters return
422. A record and its selected linked items are read from one SQLite snapshot.
The store retains current chunks, not all old text: a changed/deleted cited version
therefore shows an explicit **citation unavailable** warning and separately labeled
current material. It never reconstructs or silently substitutes the lost snapshot.
Cached Census/weather references must match the saved data fingerprint. Source
pages do not refresh providers, call AI or expose private configuration metadata.

The internal summary is based on saved fields/extracts. It is not a complete
document abstract, independently verified reporting or an automatic transcript.
The original link, exact saved passages, dates, source version and partial-coverage
notes remain visible for inspection. Wider-economy pages support the cards;
the chatbot's agreed scope remains Newark.

## Automatic official recordings

Newark's [official Videos feed](https://newark.granicus.com/ViewPublisherRSS.php?view_id=2&mode=video)
provides recording titles and explicit clip links without an API key. The regular
[archive page](https://newark.granicus.com/ViewPublisher.php?view_id=2) may show
upcoming events while recordings are already available in the Videos feed.

Discovery uses the existing nightly source-refresh job at **03:15 America/New_York**,
with up to five minutes of jitter. It revisits up to 50 saved council meetings
from the past 90 days so
a video posted after the meeting can be attached on a later successful check.
This is scheduled discovery after Newark publishes a recording, not an instant
notification or a promise that every meeting is recorded. The source receipt and
meeting page show whether the last check succeeded; a failed request retains the
previous validated link and its original check date.

Association requires an exact council body, calendar date and scheduled time.
Duplicate/ambiguous matches, malformed titles and unsupported hosts stay unlinked.
The feed reader accepts at most 2 MB and 200 rows, checks the publisher's feed
identity, rejects declarations/entities, and limits nesting and tag count. It uses
normal HTTPS validation with no redirects or automatic retries. A changed feed
format can fail safely and require an operator update; discovery is not universal.
Only supplied clip IDs are used. A public recording URL supplied directly by the
official meeting API has priority. Where the API's video URL is empty, the profile
identifies an official archive association separately. Missing video does not prove
that no recording exists; the original archive remains available.

The supplied [November 24 recording, clip 813](https://newark.granicus.com/MediaPlayer.php?view_id=2&clip_id=813&meta_id=722902)
was independently checked against the official title, date and 6:30 p.m. time.
Its clean embed retains `view_id=2&clip_id=813&autostart=0&embed=1`. The pasted
example omitted these identifiers and contained undefined time parameters; raw
iframe markup is never accepted or stored. A narrowly matched reviewed association
provides an initial fallback for this one known recording.

The app allows frames only from Newark Granicus and the supported YouTube privacy
embed host. Scripts remain restricted to this app; incoming framing remains
blocked. Players are lazy, sandboxed, have no-referrer enabled and retain official
fallback links. Granicus serves and controls its own video. This feature does not
download, rehost, transcribe or index the footage, and a video link is not voting
or budget-adoption evidence. Changed presentation links do not invalidate RAG
chunks/embeddings; changed indexed meeting facts still produce new versions.

## Storage and operation

`dashboard_preferences` is one additive table in the existing `studio.sqlite3`:
account user ID primary key/foreign key with cascade, monotonically increasing
revision, and a validated JSON list limited to seven known sections and 4,096
characters. Every account uses its own authenticated owner lookup, including
administrators. The API has no target-user selector. CSRF and an opaque account
marker protect saves; optimistic versions reject stale-tab writes with 409.
The complete settings form also works without JavaScript. No preferences or
conversation content are stored in localStorage/sessionStorage.

No new dependency, service, database server, public port, DNS record or monthly
subscription is required. Keep the current four databases, private environments,
proxy and both refresh timers. Before deployment, back up all four SQLite stores
consistently, inspect the exact committed-source candidate image and latest CI,
then activate only the app. Only the verified empty preferences table may be new
at activation; preserve every preexisting row and schema object. Rollback switches
the app/source back while retaining data; restoring live databases over new user
work is not part of this procedure. Test restores in a separate isolated directory.

The existing scheduled source import updates lexical evidence without paid
embedding/model calls. Newly changed indexed chunks still require a separately
authorized semantic indexing step. Recording-only presentation updates do not.

## Verification record

The normal full APP-003 check passed Black/Pylint, **824 unit/integration cases,
18 cumulative lesson contracts and 27 actual Chromium journeys (869 total)**.
See the [local receipt](checks/civic-widgets-local-2026-12-02.json). It covers free
facts/excerpts, archive matching/failure/retention, account/CSRF/revision boundaries,
source version gaps, live refreshes, lazy players and both Enter-enabled chat views.
The real November 24
embedded player loaded and played for over 106 seconds, then was paused. The local
free next-meeting answer reproduced December 2 at 12:30 p.m. in Council Chamber.
A disposable local account moved weather first, changed it to Wide and hid the
economy card; those choices survived a page reload and settings restored the
hidden card. The 390px chat had 16px input text and no horizontal page overflow.
A wrapped citation's blank center was caught during actual interaction, corrected
with an inline-block link, and checked by real browser navigation. Enter sent the
generic budget question and returned the reviewed four-field overview with no
model call. These are AI-operated checks,
not observations supplied by Derrick or Juan.

CI and hosted receipts will be linked here after the corresponding
checks finish. Fixture tests establish checked behavior under controlled inputs;
they do not establish general AI answer accuracy, every upstream video, user
understanding, Juan's work, instructor acceptance or a new Canvas submission.

The [candidate receipt](checks/civic-widgets-candidate-2026-12-02.json) records
an actual isolated refresh of three saved schedules: two recordings matched,
including November 16 clip 812 as well as November 24 clip 813. It also records
the network-disabled candidate image check: all 100 shipped application/tooling
files matched committed bytes; ten routes, hashed assets, lazy video, briefing
preselection and preference persistence passed using disposable databases.
A directory-permission packaging failure was caught before activation and fixed
by normalizing the public source modes and rebuilding without cached COPY layers.
The working live image remained unchanged during these checks.

The first Linux CI job passed all 869 checks. Its Windows counterpart stalled
beyond its configured limit, and no complete log was downloadable at this point;
it is not counted as passed. A new documentation commit starts a fresh attempt
while preserving the exact functional source and the earlier check record.
