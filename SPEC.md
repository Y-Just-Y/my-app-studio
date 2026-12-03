# App Studio decisions

The durable agreement between learner and AI. Update only agreed decisions and
actual evidence; pending is a valid state. Keep explanations/help in
[LEARNING.md](LEARNING.md), not a second copy here.

## Current stage

- **Current feature:** Contextual free meeting answers using the public profile snapshot, alongside account dashboard layouts, source readers and automatic recording discovery.
- **Status:** APP-003 is present in merged PR #6. The authorized extension has real Newark ETL, SQLite/FTS5, sqlite-vec embeddings, hybrid retrieval and an OpenAI chatbot. Local full checks passed November 10, 2026. Hosted verification and publication are recorded separately below.
- **Next step:** Retain the deployed contextual-answer extension and its published evidence; Windows CI remains unfinished, so keep PRs #20/#22 in draft. Retain each teammate's actual contribution/check notes separately. Preserve individual/Plan/Build/Review 3 history and private reflection boundaries.
- **Implementation marker:** 3 after explicit cumulative APP-003 checks passed; normal full check also passed.

This repository owns application code. The original three lessons did not include
deployment; the later explicit request authorizes a separate Civic host and
subdomain. Existing Asteri deployment and root-domain records are outside that
extension. Prepared helpers are not evidence that a feature works.

## Concise Civic replies · December 3, 2026 Eastern

Derrick approved shorter chatbot replies after the towing follow-up put a long
statutory excerpt before the answer. [Issue #26](https://github.com/Y-Just-Y/my-app-studio/issues/26)
tracks the change. Free chat now leads with the requested schedule or topic and
keeps longer cited excerpts in an optional disclosure. Signed-in AI answers are
prompted to give the answer first in plain language and expand when useful.
Keep current-source checks, meeting selection, citation links, material caveats
and usage controls in the existing two modes.

## Civic portfolio refresh · December 3, 2026 Eastern

Derrick requested that the Newark Civic case study reflect the new chatbot and
recent completed work. [Issue #24](https://github.com/Y-Just-Y/my-app-studio/issues/24),
branch `codex/portfolio-civic-update`, and
[the presentation update record](docs/portfolio-civic-update.md) track this
AI-assisted change. Keep the established portfolio voice/design and original
attribution, update the Civic home-card preview, and show actual dated screenshots,
features, safeguards and release/recovery evidence. Describe the implemented
SQLite/FTS5/vector stack accurately; do not claim a graph database or a newly
trained LLM. Preserve private reflections, the separate group record, all existing
backend/security/data behavior and graded-submission history. Verify desktop and
phone reading and the public evidence links before publishing to the existing host.
Two allowlisted read-only image routes under `/portfolio/static/` use the current
personal-domain proxy namespace without widening its existing matcher.
[Draft PR #25](https://github.com/Y-Just-Y/my-app-studio/pull/25) and the
[hosted receipt](docs/checks/portfolio-civic-hosted-2026-12-03.json) record the
published source `e9d96b9`, 926 local checks, Linux CI, live browser/HTTPS evidence
and separate before/after four-database restore checks. Windows remains
unverified at that checkpoint; no new submission or human review is claimed.

## Free meeting context · December 3, 2026 Eastern

Derrick reported that asking what happened in the latest meeting provides too
little context. He requested project notes, then explicitly chose implementation
now. [Issue #21](https://github.com/Y-Just-Y/my-app-studio/issues/21), branch
`codex/civic-context-answers`, tracks the AI-assisted change and
[the context guide](docs/civic-meeting-context.md) records behavior and checks.

Reuse one read-only snapshot of the public source profile, current passages and
selected agenda records linked by official event ID. Interpret latest/last/recent
as the latest past saved listing, filtering before the catalog limit. Free mode
assembles checked fields and relevant copied excerpts without a model, embedding,
upstream request, new database or private-draft access. Keep question topics
within the selected meeting and cite each current passage used.

Keep only a versioned public meeting reference in page memory for follow-up
questions. Show the selected meeting and a Clear control, validate both reference
fields on the server, and reject changed context instead of silently changing its
meaning. Explicit dates/latest/next select new context; unrelated supported data
questions clear it. Paid mode retains its existing input and usage boundary.
Schedules, agenda publication labels, reported matter status and video/minutes
links do not establish occurrence, discussion or votes. Unsupported outcomes
remain gaps. Preserve coursework history and actual teammate evidence separately.

**Verified release:** source `ee1518c` activated December 3 at 10:10:52 a.m.
Eastern. Full local APP-003 checks passed Black/Pylint, 865 unit/integration
cases, 18 contracts and 41 actual Chromium journeys (924 total). Linux CI passed
on this functional source; Windows is still running/unverified and
[PR #22](https://github.com/Y-Just-Y/my-app-studio/pull/22) stays a draft.
An isolated Linux image matched 101 shipped source files and passed ten pages,
free overview/follow-up, stale context, short-date override and older-profile
retention checks. Hosted checks passed thirteen pages/seventeen hashed assets.
Actual browser checks confirmed useful topics, source priority, explicit date
changes, an unsupported vote question and “this meeting” on an older profile.
All existing table rows/schema objects, paid usage, approved admin role,
configuration/proxy/timers and the shared group record were preserved. Separate
before/after four-database restores passed. All three paid-ledger tables remained
identical through deployment and five free browser questions. No model or
embedding calls were made. See the [hosted receipt](docs/checks/civic-context-hosted-2026-12-03.json).

## Personal dashboard and source readers · December 2, 2026 Eastern

Derrick requested a compact chatbot, signed-in layout customization, readable
source pages, direct answers without paid model calls, one primary citation with
optional additional sources, and a profile for each meeting. He supplied the
official November 24 Granicus recording and then requested automatic discovery
of future recordings. [Issue #19](https://github.com/Y-Just-Y/my-app-studio/issues/19),
branch `codex/civic-widgets-and-sources`, tracks the AI-assisted implementation.
See [the feature and operations guide](docs/civic-widgets-and-sources.md).

Keep the current FastAPI/SQLite/vanilla JavaScript design. Seven known dashboard
sections can move up/down, use standard/wide responsive widths and be hidden or
restored from settings. Store only the signed-in account's validated layout in
one additive account-database table; retain all existing users, roles, sessions,
usage, drafts, publications, corpus and vectors. Do not use browser storage for
conversation/account data. Free answers use bounded saved fields or explicitly
labeled quoted excerpts; optional paid AI retains all existing guards.

Source pages preserve the saved version, original link, dates and coverage limits.
An unavailable old citation stays a visible gap. Meeting pages show selected
linked agenda items, file numbers/statuses, scheduling fields, documents and a
click-to-load official player. Video links are presentation metadata, separate
from indexed evidence. Match the official public recording feed by exact council
body, date and time; uncertain matches stay unlinked. Use the existing nightly
03:15 America/New_York job and revisit recent saved meetings for delayed videos.
No automatic transcription, media rehosting, model call or embedding purchase is
authorized by recording discovery. Local checks, hosted verification and actual
teammate/class evidence remain separate.

**Verified release:** source `7883003` activated December 2 at 01:48:56 a.m.
Eastern. Normal local APP-003 checks passed Black/Pylint, 824 unit/integration
cases, 18 contracts and 27 Chromium journeys (869 total); Linux CI passed on the
functional source and the documentation retry. [PR #20](https://github.com/Y-Just-Y/my-app-studio/pull/20)
remains a draft. Both Windows CI attempts stalled and were cancelled after
20 minutes, with logs
unavailable; neither is counted as passed and the cause remains unresolved.
Actual hosted checks found five recording matches across nine saved schedules,
verified the live player/Enter/source links/mobile controls, and preserved four
databases across activation, restart and a separate restore that included a saved
preference. Original usage/admin/proxy/environments/timers and the shared group
record were retained; only the disposable test identity was removed. No paid model
or embedding calls were made. Budget/weather check failures and 11/20 semantic
coverage remain explicit in the [hosted receipt](docs/checks/civic-widgets-hosted-2026-12-02.json).

## Checked release completion · December 1, 2026 Eastern

Derrick requested the remaining Review 3 work after the current Canvas entries
were read directly. Individual portfolio/RAG is due December 3 at 1 p.m. Eastern;
group evidence is due December 11 at 11:59 p.m., with the group demo completed
by December 10 at 2:20 p.m. Earlier dates in historical records stay historical.

Complete the agreed separate-reviewer workflow: revision/source-bound review,
requested changes or approval, explicit owner publication, sanitized public
snapshots and withdrawal/re-review after editing. Keep current sign-in/CSRF,
private-draft permissions, source writer coordination, usage guards and the
existing four-database/host boundary. Model tools remain read-only. Add public
RAG/group portfolio cases and recorded contact/link/keyboard/mobile checks.

[Issue #17](https://github.com/Y-Just-Y/my-app-studio/issues/17), branch
`codex/civic-checked-release`, and the [release guide](docs/checked-release.md)
track AI-assisted engineering. The normal full check passed Black/Pylint,
638 unit/integration cases, 18 cumulative contracts and 14 real Chromium
journeys (670 total). New checks cover 34 review/publication regressions, six
portfolio route cases and three browser journeys. Root review corrected a stale
source case so the reviewer can request changes while approval stays blocked.
Derrick explicitly approved public contact dfp@njit.edu and confirmed Juan's
work remains pending. Functional source `2c7399a` passed Linux/Windows CI and actual hosted answer/refusal, paired-presentation, permissions/workflow, repeated official import and restart/restore checks. The curated receipt distinguishes actual provider/API operations from fixtures. A returning browser then exposed cached unversioned CSS; content-versioned asset URLs and two regressions address it, with final patch deployment/browser proof recorded separately.
Juan's actual work, cross-review, human research feedback and contribution lines
are not supplied by automated tests. No new learner quote, grade, merge or Canvas
submission is claimed.

## Guarded AI assistant and meeting summaries · December 1, 2026 Eastern

**Agreed scope:** Derrick approved a more capable Newark AI assistant and
explicitly requested researched protection against token exhaustion and prompt
injection. He also requested a per-meeting Summarize button for signed-in users.
Use current Newark council/budget records, cached Newark weather and same-vintage
city statistics. The earlier Newark-only chatbot decision remains in effect;
the wider national/world economy cards are separate dashboard context.

**Decisions:** one strictly validated read-only evidence tool, one dispatch and
at most two Responses calls, with an optional single existing hybrid query
embedding for record search. No model-selected arbitrary URL, SQL, command,
import, account/draft read, sharing or publication tool is exposed. Source
instructions are untrusted evidence. The server computes population, income
and poverty differences with their units/year/MOEs retained. Citations and
version/freshness checks support inspection; they do not prove entailment or
eliminate prompt injection.

**Paid access:** sign-in, CSRF and UUID nonce required. Shared persistent limits
cover chat, summary previews and existing AI briefing creation: five paid
operations/client/five-minute window, ten/account/UTC day, thirty/app/UTC day;
50,000 tokens/account/day, 200,000/app/day, and a persistent 1,000,000-token pilot
ceiling across all days until operator review. Reserve conservative input bytes
plus framing/output allowance before each call; reconcile validated usage,
count reasoning once, and retain unknown reservations. Reject replay/concurrent
work and automatic paid retries. These are application controls, separate from
provider billing enforcement. Explicit trusted embedding/evaluation CLIs retain
their existing separately authorized boundary. Free source search has its own
existing abuse ceiling and remains independent of the paid ledger.

**Summary behavior:** an explicit member click selects one public saved meeting
passage and up to four linked selected agenda passages. Show a cited preview;
do not save/share/publish it automatically or imply complete minutes, occurrence
or voting results. Existing Create briefing remains an explicit draft workflow.
Admin accounts use the same paid limits as members.

**Work record:** [issue #15](https://github.com/Y-Just-Y/my-app-studio/issues/15),
branch `codex/civic-assistant-guards`. AI assists research, implementation and
checks at Derrick's request. See the
[primary-sourced safety review](docs/research/civic-ai-safety.md).
Normal full APP-003 checks passed: Black/Pylint, 598 unit/integration tests,
18 cumulative contracts and 11 actual Chromium journeys (**627 total**).
The checks include 39 controlled assistant/adversarial cases, real HTTP/gateway
accounting with an offline transport, all three paid web paths, restart/replay,
and six new UI journeys. See [local evidence](docs/checks/civic-assistant-local-2026-12-01.json).

**CI, activation and API trial:** source `36c7e53a799500becf53d41821ffefed06429fb1`
passed [Linux/Windows CI](https://github.com/Y-Just-Y/my-app-studio/actions/runs/46583320283):
627 Linux checks passed; Windows passed 625 with two OS-specific symlink skips.
The existing Civic app activated December 1 at 05:35:31 UTC, image prefix
`6508af71c670`, healthy and preserving prior four-database tables, account roles,
environment/proxy and timers at activation.

Two disposable-member HTTPS operations passed AI inspection: the 2025 ACS
poverty comparison retained Newark 20.7% ±3.5, Jersey City 13.5% ±2.3 and the
server's 7.2-percentage-point difference without a significance claim; a preview
of meeting `302237` retained the December 2 scheduled 12:30 p.m. Council Chamber
details, two First Reading agenda topics and partial-coverage/occurrence limits.
Three Responses calls used 3,785 input and 759 output tokens (4,544 total),
zero embeddings and no automatic retries. Replays returned 409 with unchanged
usage, and the deterministic credential override made zero model calls.
The test identity/session cleanup completed, charges were retained and no draft
was created. These two examples are not general model-quality evidence.

**Restart/recovery and interface:** all four databases’ complete table
fingerprints, charged usage and circuit survived one ordinary app-only restart.
A separate network-disabled four-database restore matched every archived table.
Original users/admin, private drafts, corpus and vectors were preserved; proxy,
private environments, Compose and both timers stayed unchanged. Hosted signed-out
1280px/390px pages were readable without horizontal overflow, with free search
default and sign-in prompts for paid AI/meeting summaries. Authenticated
production behavior was verified with isolated HTTPS calls; controlled Chromium
fixtures cover signed-in UI states. Open-Meteo later timed out during TLS
connection; saved weather stayed explicitly stale and scheduled checks continued.
See the [hosted receipt](docs/checks/civic-assistant-hosted-2026-12-01.json).
This does not establish Juan's work/review, learner explanations or a Canvas submission.

## Public-data dashboard · November 30, 2026 Eastern

**Agreed extension:** Derrick requested real API-backed debt and Census data,
current council coverage, automatic updates and a working Civic clock with
condition-driven weather animation. Use the existing Civic host and visual
system. Do not add another database service, hosting subscription or frontend
framework. Implementation, research and checks are AI-assisted at his request;
these checks do not establish Juan's work or a new Canvas submission.

**Decisions:** keyless Treasury, IMF DataMapper, Legistar and Open-Meteo; a free,
privately configured Census key. Compare Newark, Jersey City and Paterson in
one ACS vintage with margins of error. The world figure is general-government
gross debt as a percentage of GDP, with the projection separately labeled.
Retain the introduced-budget status and reviewed extract. Weather uses original
SVG/CSS scenes, current model readings and the next three full forecast days;
the clock uses America/New_York time and reduced-motion preferences.

**Boundaries:** source-specific refresh intervals, atomic public JSON cache,
last-good data with visible failure/age warnings, and read-only public HTTP
routes. Only selected council records enter the existing SQLite/FTS corpus;
economic/weather readings are dashboard context. Embedding/model requests stay
explicit and are not part of automatic refresh. The data worker receives only
the Census credential, never the application/OpenAI configuration.

**Evidence:** [issue #13](https://github.com/Y-Just-Y/my-app-studio/issues/13),
branch `codex/civic-live-data`. Normal full APP-003 checks passed: Black, Pylint,
492 unit/integration tests, 18 cumulative contracts and five real Chromium
journeys (**515 total**). New checks cover malformed sources, unavailable keys,
units, annotations, cache privacy, independent failures, refresh intervals,
selected council import, public HTTP boundaries, condition animation, clock
movement, failed-refresh persistence and reduced motion. AI browser inspection
also checked desktop and 390px layouts. See the
[data guide](docs/civic-live-data.md) and
[local receipt](docs/checks/civic-live-local-2026-11-30.json).
**Hosted verification:** [draft PR #14](https://github.com/Y-Just-Y/my-app-studio/pull/14)
is stacked on the briefing branch. Source `c621fa0` passed
[Linux/Windows CI](https://github.com/Y-Just-Y/my-app-studio/actions/runs/46577815954)
and activated at 11:48 p.m. Eastern. All five actual feeds returned `ok` over
HTTPS. The selected council import added three sources, preserving all 16
existing source versions, all private database fingerprints, budget rows and
existing vector bytes. Current coverage is 19 sources/20 chunks/11 compatible
vectors; newly imported passages are searchable lexically. The app-only
recreation retained the saved readings. The first scheduled run at 11:50 p.m.
succeeded and skipped all providers correctly because their intervals had not
elapsed. Caddy and the nightly budget timer were preserved. Four-database
archives taken before and after activation each passed a separate,
network-disabled restore with matching integrity and table fingerprints.
No model or embedding request was made. See the
[hosted receipt](docs/checks/civic-live-hosted-2026-11-30.json).

## Newark Briefing Desk · November 30, 2026 Eastern

**Agreed slice:** Derrick requested meeting selection and a Create briefing page
on the existing Civic site for himself and Juan. This adds an editable saved
draft to selected imported meeting and linked agenda records. Source-based
drafting is the default; explicitly selected AI assistance uses the existing
bounded provider and shared request ceiling. This request does not establish
Juan's implementation or review contribution.

**Access and evidence:** use existing Civic accounts and CSRF/session helpers.
Only the author edits; an explicitly assigned existing Civic account may read
the draft. GitHub identity does not automatically establish a Civic identity.
Keep private drafts in a separate persistent database, outside the public RAG
corpus. Preserve the source passages, versions and hashes used for each draft;
show when current source content differs. Saved output remains a draft.
Approval, review decisions and public briefing publication are later scope.

**Work record:** [issue #11](https://github.com/Y-Just-Y/my-app-studio/issues/11),
branch `codex/newark-briefing-desk`. AI assists implementation and checks at
Derrick's request. Technical checks, deployment, teammate review and a Group
Build submission must be recorded separately after they actually occur.

**Implementation and local checks:** `app/civic_briefings.py` stores immutable
source snapshots in private `briefings.sqlite3`; `app/features/briefings.py`
serves the meeting selector, creation, owner editing and reviewer reading.
Two templates and `briefings.css` provide the workspace. The normal full check
passed November 30 with `PYTHONTZPATH=`: Black, Pylint, 290 unit/integration tests,
18 cumulative APP-003 contracts and four real Chromium journeys (312 total).
Twenty focused briefing tests cover access, CSRF, replay, source changes,
revision conflicts, escaping and mocked AI boundaries; they make no model calls.
An additional AI browser inspection used disposable local accounts and copies
of public records: creation, editing, reload, process-restart persistence,
reviewer reading and simulated changed-source warnings worked. Desktop and
390px layouts had no horizontal overflow. These observations are AI checks,
not Juan's review or an evaluation of briefing quality.

**Hosted verification:** [draft PR #12](https://github.com/Y-Just-Y/my-app-studio/pull/12)
publishes source revision `574fc35`; its
[Linux/Windows CI](https://github.com/Y-Just-Y/my-app-studio/actions/runs/46569865034)
passed before activation on November 30 at 10:43 p.m. Eastern. The existing
Civic app now serves `/briefings`; the proxy and nightly timer were preserved.
A disposable-account HTTPS journey created/edited a source draft and created
one actual `gpt-5-mini` draft with the three permitted current citations. Both
survived an ordinary app restart, along with the owner session and reviewer
boundary. The actual answer retained the November 24 schedule, towing/impound
and salary agenda context without claiming votes or occurrence. This is one
AI-inspected example, not a quality comparison or Juan's review.

The temporary test accounts and drafts were removed. Four private SQLite backups
were restored from the saved archive into separate temporary files; integrity
and every table fingerprint matched. Prior account user rows, public corpus,
source versions and vector bytes were preserved. Semantic coverage remains
11/17 current passages; no embeddings were refreshed. The existing portfolio
also returned HTTPS 200. See [the feature guide](docs/newark-briefing-desk.md),
[local checks](docs/checks/newark-briefing-local-2026-11-30.json) and
[hosted receipt](docs/checks/newark-briefing-hosted-2026-11-30.json).
The PR remains unmerged; Group Build submission and teammate contributions are
not established by these technical checks.

## Professional portfolio · Local draft, November 10, 2026

**Scope:** prioritize the individual deliverables by adding a professional
portfolio at `/portfolio` in the existing FastAPI app. Reuse the combined Plan's
cloud/platform direction and Layout A, with projects and evidence first.
The learner explicitly requested LWDGY ASTERI as another featured project,
covering experience with RAG, CI/CD, Docker and server configuration.

**Draft content:** introduction, Newark Civic Pulse and LWDGY ASTERI featured
cards, Docker/server and account-permission coursework, skill-to-evidence links,
about/profile links, and a clearly planned group-case-study placeholder. RAG/ETL
evidence belongs to Newark. ASTERI supports Docker/server and signed release
workflow evidence. Its private source repository is not offered as public proof.
The current ASTERI gate documentation supersedes older Actions deployment prose.

**Files:** `app/features/portfolio.py`, `app/templates/portfolio.html` and
`app/static/portfolio.css`; router registration in `app/main.py`.

**Review:** The learner confirmed that the proposed introduction accurately
describes them and asked to keep it. That wording is approved. The learner subsequently identified design, server setup, Docker, testing and
release decisions as their work, then clarified ownership of all project work.
The ASTERI page records end-to-end ownership with AI assistance explicit.
Preferred profile/contact links and resume/LinkedIn still need review.
No graduation date, work history or unaided authorship is inferred. AI drafted
the page and the summaries. The learner's November 11 browser observation and
keep decision are recorded below; their November 16 RAG check reason is recorded
in [LEARNING.md](LEARNING.md). Juan's November 17 portfolio feedback is recorded
below; independent claim verification and RAG peer checks remain pending.

**Release record:** Review branch `codex/individual-portfolio` is based on the
checked RAG branch. [Draft PR #8](https://github.com/Y-Just-Y/my-app-studio/pull/8)
and the combined individual record track the current CI and hosted state.
Local previews, repository publication and verified deployment are separate
observations; a draft PR does not establish a merge or peer approval.

**AI checks:** Black/Pylint, 196 unit/integration tests, 18 lesson contracts and
three existing Chromium journeys passed. The new public page returned 200
without an account. Its internal anchors resolved; desktop and 390px mobile
layout were visually inspected with no horizontal overflow. Keyboard navigation
focused the skip link and activated the main content target. These are AI checks.

**Learner review, November 11, 2026 Eastern:** “I clicked the ASTERI case study
and it clearly shows the work I did”. The learner chose to keep it and requested
the Newark group Plan next. This records their own observation and decision.
The November 16 RAG check reason is recorded in [LEARNING.md](LEARNING.md);
Juan's later portfolio feedback is recorded below. Independent claim verification
remains pending.

### Portfolio peer feedback · November 17, 2026 Eastern

**Third-party feedback (paraphrase):** Derrick supplied Juan Baez's portfolio
feedback. Juan identified the cloud/platform and infrastructure direction through
Linux, networking, Docker, CI/CD, deployment and AI/data work. He highlighted
ASTERI's Docker, server, reverse-proxy and deployment/maintenance work as the
clearest example, and asked for shorter, plainer project descriptions so visitors
can understand the projects quickly.

**Change:** Simplified the featured project descriptions/evidence notes, two
supporting descriptions, and ASTERI's opening and problem paragraphs. The approved
introduction, ownership and AI-assistance disclosures, evidence links, historical
dates, release policy and technical limits remain unchanged.

**Retest (AI checks):** The normal full repository check passed November 17
with `PYTHONTZPATH=`: Black, Pylint, 270 unit/integration tests, 18 APP-003
contracts and three real Chromium journeys. The source fingerprint stayed stable.
AI visual review checked the portfolio and ASTERI opening at desktop and 390px
width, and the complete hosted group draft at both widths with six readable
tables and its external stylesheet. No horizontal page overflow was observed.
Juan's feedback describes the earlier portfolio; a peer response to the revised
wording has not been recorded. The group draft route serves a fixed reviewed
public snapshot, separate from the RAG corpus and private account files.

**Publication and delivery:** [PR #10](https://github.com/Y-Just-Y/my-app-studio/pull/10)
published the changes at application revision `25696c6`.
[Linux and Windows CI](https://github.com/Y-Just-Y/my-app-studio/actions/runs/44147712710)
passed for that exact revision. The existing Civic app was updated November 17
at 1:28 p.m. Eastern; the portfolio, ASTERI case study,
[public group Plan](https://civic.lwdgyasteri.com/group-plan) and stylesheet returned
HTTPS 200. The app is healthy. A fresh private backup passed integrity checks;
all three live databases retained their table counts and content fingerprints
after the app-only restart. Proxy configuration/start time and the enabled nightly
refresh timer stayed unchanged. No paid model calls were needed.

Safari verified both requested updated Canvas attempts on November 17: individual
at **1:29 p.m. Eastern** and group at **1:30 p.m. Eastern**, each with Additional
comment exactly **Updated submission**. Canvas labels these later attempts late.
The original November 16 **9:43 p.m. Eastern** on-time submissions remain the
earlier attempts; no grade or late-penalty outcome is inferred. Juan's repository
WRITE access is active. His own group submission, detailed task agreement, group
research review and revised-copy retest remain separate pending work.

### LWDGY ASTERI case-study draft

The approved introduction remains unchanged. A new local page at
`/portfolio/projects/asteri` covers the jewelry storefront and management
workspace, React/TypeScript/Express/Firebase boundaries, Docker and proxy setup,
and the signed build/test/release flow. The portfolio card links to this page.
Shared layout moved into `app/templates/portfolio_base.html`; case content is in
`app/templates/portfolio_asteri.html` and its page styles in `portfolio.css`.

The evidence brief used the private application's cached November 3 main
snapshot and the release gate's later documentation, rather than treating the
older dirty application checkout's README as current. The October 9 cutover
record documents unsigned-image rejection before state change and successful
signed-image acceptance with matching HTTPS revisions. Counts of 31 host gates,
13 application stages and 106 browser tests are explicitly dated historical
results. A separate October 1 sandbox retry/expiry result is labeled sandbox.
No ASTERI tests, releases or server operations were run to author the case study.

The public-facing summary excludes private repository links, credentials,
operational addresses, trust material and customer/test identifiers. It makes no
claim about present server uptime, measured sales impact, live-payment readiness
or unaided authorship. For the contribution statement, the learner reported handling design, server
setup, Docker, testing and release decisions, then clarified “I did everything.”
The page uses a concise paraphrase of that statement: end-to-end ownership,
including development, with AI assistance acknowledged. This is learner-reported
contribution, not an inference from commit authorship or a claim of unaided work.

**Case-page verification:** The normal full check passed with Black/Pylint,
196 unit/integration tests, 18 lesson contracts and three Chromium journeys.
An earlier existing login journey timed out waiting for navigation after the
server had returned its 303 and dashboard 200; the unchanged targeted journey
and the subsequent complete run both passed. No assertions or timeouts were
weakened. Anonymous portfolio/case requests returned 200 with the existing CSP;
the approved introduction remained exact, anchors resolved, and rendered links
contained no private source-repository URLs. Desktop and 390px mobile layouts
were checked with no horizontal overflow, and the keyboard skip link reached
main content. These are portfolio-page checks, not a rerun of ASTERI's historical
release or sandbox acceptance.

## Newark RAG extension · November 10, 2026

**Authorized scope:** replace the Docker-document corpus with public Newark
records, explain and implement ETL/chunking/retrieval, add a testable AI bot,
research primary arXiv papers and the professor's repository, and document actual
results against the existing combined assignment record. A separate DigitalOcean
host is authorized up to $6/month and initial OpenAI usage up to $5.

**Implementation:** `civic_import.py` and `app/civic_etl.py` extract bounded
Legistar JSON, normalize IDs/dates/URLs/metadata, preserve hashes and versions,
split paragraphs at a 1,600-character cap and load `app/civic_store.py`'s separate
SQLite/FTS5 store. `civic_embed.py` explicitly creates model/hash-bound embeddings
through `app/civic_vectors.py`. `app/features/civic.py` combines keyword and
vector rankings and exposes `/ask`, source search and protected ingestion.
`app/civic_ai.py` supplies bounded structured OpenAI answers and validates citation
IDs. Rust, NATS and native graph storage are deferred with reasons in the research.

**Observed data:** seven sources/eight chunks, five recent meetings and two
selected November 5 agenda items. Repeat import returned seven unchanged. Two
expired original meeting pages were replaced by verified same-ID official API
references, with original URL/status retained. All eight current chunks have real
`text-embedding-3-small` vectors at 1,536 dimensions. No account data is imported.

**Actual checks:** Black/Pylint and 196 unit/integration tests, 18 APP-003
contracts and three Chromium journeys passed. The frozen five-question run saved
actual retrieval ranks, context, model answers and citation support reviews.
Keyword and hybrid each covered all expected source sets for 4/4 supported
questions; vector alone did for 3/4. The budget question was refused. Paragraph
and fixed 1,600-character boundaries both yielded eight chunks and preserved five
schedule spans; no advantage was observed. See [results](docs/research/newark-results.md).

**Boundary:** this is an anonymous public-record snapshot, not a complete calendar
or proof of ordinance adoption. Fixture tests, AI inspection, real model results,
hosted operation and Derrick's own explanation are distinct evidence. The
[requirement map](docs/research/newark-requirements.md) keeps personal reflection,
human peer feedback, portfolio implementation and Canvas submission pending.

**Hosted result:** [chatbot](https://civic.lwdgyasteri.com/ask) and
[research](https://civic.lwdgyasteri.com/research) are public over verified HTTPS
on the separate $6/month host. Deployed application revision `65c0e4914d18`
preserves seven sources/eight chunks/eight vectors after restart. One actual
public AI question returned the correct listed time/location and source citation;
anonymous ingestion returned 401 and missing-CSRF chat returned 403. A private
SQLite backup and separate temporary restore matched integrity, source/version
fingerprints and vector bytes. See the
[public request receipt](docs/research/newark-hosted-check.json) and
[recovery receipt](docs/research/newark-recovery-check.json). The user's latest
scope keeps the chatbot focused on Newark data; research explanations remain on
the research page. Existing Asteri services and DNS records were left intact.

## Reviewed budget and automatic source checks · November 16, 2026

**Scope:** the learner supplied Newark's official 2026 introduced-budget PDF and
requested searchable budget data, populated website figures and automatic source
checks. This extension uses the existing separate Civic host and public sources;
it adds no paid infrastructure. AI assistance in extraction, code and checks is
explicit. These changes are individual prototype work, not completed group work.

**Representation:** the 105-page image scan has no selectable text. Local OCR and
visual inspection produced a reviewed, SHA-256-bound extract covering selected
facts on PDF pages 1, 3, 4 and 6. Two short passages keep year, introduced status,
USD, distinct monetary definitions and page references together. Introduction
date is unknown; blank certification templates do not establish adoption.
The four summary figures are $880,149,264.94 excluding reserve, $20,351,000.00
reserve, $900,500,264.94 including reserve and $288,267,071.55 municipal-budget
taxation. The remaining budget pages are not indexed.

**Refresh:** a separate server job checks at most five council records and the
fixed budget URL around 3:15 a.m. America/New_York. A shared OS writer lock prevents
overlap. Successful sources update versioned FTS5 passages; failed sources keep
their prior records and verification dates. A changed budget scan requires a
new reviewed extract. Nightly runs contain no API key and make no paid embedding
or generation calls. Semantic coverage is shown independently and refreshed only
by the explicit embedding command.

**Current source-access limit:** normal TLS-verified requests to the PDF returned
403 on both Mac and Civic host. The official PDF was saved through Safari and
verified locally. This permits the initial checked import, not a claim that
unattended PDF access works. The public refresh status must expose partial or
failed checks without making the saved budget look newly verified.

**Checks and release:** Black/Pylint, 268 unit/integration tests, 18 cumulative
APP-003 contracts and three actual Chromium journeys passed November 16. The
budget status checks include a false approved claim with a valid citation and
the resolution-wording bypass found during independent AI review. Desktop and
390px mobile review found no page overflow; source search returned the reviewed
table passage. Application revision `69b7210` is deployed with both Linux/Windows checks passed.
The initial two-source budget import preserved accounts and the original chunks.
The enabled nightly job added one council record and reported a partial result
for the blocked budget fetch. After one explicit embedding import, the live
corpus has ten sources, eleven chunks and eleven compatible vectors. One actual
introduced-total generation and one deterministic approved-total refusal passed;
a separate backup/restore matched the new source/chunk versions and vector bytes.
See [hosted extension receipt](docs/research/newark-budget-check.json).
The original November 10 evaluation remains unchanged. See
[budget methods and results](docs/research/newark-budget.md) for this separate
corpus extension and its actual validation boundary.

## APP-001 · Branded homepage

**Scope:** make the neutral FastAPI homepage express one chosen identity with
a simple original SVG mark, coherent copy, navigation and shared style tokens.
Keep account actions honest about their unfinished state. Approved previews cover local decisions, public funding/debt context, deadlines, symbolic conditions clock and city comparisons. No live APIs, verified events, risk method or numerical figures are supplied in APP-001. Leaders, official department links and news remain future scope.

| Decision | Agreement |
|---|---|
| Visitor and concrete use situation | Newark resident understanding local decisions, with city comparisons for context. |
| Reused IS117 brand, or name / promise / primary archetype | New identity: Newark Civic Pulse. “Understand your city. Compare the context. Know what’s next.” Sage archetype. |
| One visible choice and visitor benefit | Source/update labels support checking provenance and freshness. Approved civic newsroom direction: charcoal, warm ivory and orange; stronger architectural N mark; local decisions, deadlines and public money first, with a smaller conditions clock. Previews clearly disclose no live data. |
| Own issue / branch / PR | [Issue #1](https://github.com/Y-Just-Y/my-app-studio/issues/1), `codex/app-001-civic-pulse`; [merged PR #2](https://github.com/Y-Just-Y/my-app-studio/pull/2). |

**Keep when:** the agreed identity is visible and usable at desktop/narrow widths;
full foundation + APP-001 checks pass; AI review and the learner's actual check
interpretation/browser observation/keep reason are recorded; reviewed evidence
and verified GitHub state are linked below.

## APP-002 · Signup, login and logout

**Scope:** add browser forms and REST behavior for member signup, login, a private
dashboard and logout backed by SQLite. Reuse the prepared password/JWT/CSRF/session
helpers; keep data local. New accounts cannot choose their role.

| Decision | Agreement |
|---|---|
| Expected public/private behavior and account flow | Signup, login, private dashboard and logout. New accounts are regular members. Anonymous dashboard visits redirect to login; authenticated members see their dashboard. |
| Valid and rejected cases to demonstrate | Valid signup/login; reject duplicate/invalid signup, role input, wrong passwords, missing CSRF and revoked sessions. |
| Own issue / branch / PR | [Issue #3](https://github.com/Y-Just-Y/my-app-studio/issues/3), `codex/app-002-accounts`; [merged PR #4](https://github.com/Y-Just-Y/my-app-studio/pull/4). |

**Keep when:** the agreed forms/API work; duplicate/invalid signup and wrong
credentials are rejected; passwords are hashed; authentication uses validated,
expiring JWTs with protected cookies and CSRF; private requests require a live
session and logout revokes it. Full cumulative checks, AI review, actual learner
contributions and GitHub state are recorded. This is not a production-security certification.

## APP-003 · Server-enforced roles

**Scope:** enforce a small member/admin boundary in the API and browser. Assign
roles only through the trusted local terminal command; use current server-side
permissions, including for an existing session after a role change.

| Visitor | Homepage | Member area | Admin area/API |
|---|---|---|---|
| Anonymous | Allowed | Login required | Login required |
| Member | Allowed | Allowed | Forbidden |
| Admin | Allowed | Allowed | Allowed |

| Decision | Agreement |
|---|---|
| Intended admin-only result | Only current admins can open the protected overview at /admin and /api/admin. Anonymous HTML redirects to login, anonymous API returns 401, members receive 403. New signups remain members. |
| Actual allowed/denied request evidence | Cumulative contracts verify anonymous 401, member 403, admin 200 and immediate role downgrade enforcement on existing sessions. |
| Own issue / branch / PR | [Issue #5](https://github.com/Y-Just-Y/my-app-studio/issues/5), `codex/app-003-roles`; [merged PR #6](https://github.com/Y-Just-Y/my-app-studio/pull/6). |

**Keep when:** a direct request cannot bypass the role boundary, role changes
take effect as specified, new signup remains member-only, and full cumulative
checks plus AI review pass. Link the learner's actual interpretation/observation,
reviewed record and verified GitHub result. Hidden navigation alone is insufficient.

## Evidence

Link actual files/checks and the student's own issues/PRs. No fabricated URLs,
customer research or claims that a timestamp proves learning.

| Feature | Files / own issue / PR | Actual checks and learner observations | Kept / GitHub state |
|---|---|---|---|
| APP-001 | [Issue #1](https://github.com/Y-Just-Y/my-app-studio/issues/1); [brand](app/brand.json), [homepage](app/templates/home.html), [shared shell](app/templates/base.html), [styles](app/static/site.css), [logo](app/static/logo.svg) | Black/Pylint passed; 98 foundation/unit tests, 2 APP-001 contracts, 2 Chromium journeys passed. AI reviewed 1440px desktop and 390px mobile layouts; keyboard skip link and primary CTA passed. These checks passed again after the newsroom revision; desktop/mobile visual review also completed. Learner explained the CTA check limits and noticed source/date/no-live-data labels in the first design, then requested revision. Learner noticed the logo/orange first, found local decisions easier to find, and chose to keep the revision. | Kept; PR #2 merged, issue #1 closed, check/windows passed |
| APP-002 | [Issue #3](https://github.com/Y-Just-Y/my-app-studio/issues/3); account routes and templates | Black/Pylint; 98 foundation tests, 14 cumulative contracts and 2 Chromium journeys passed. Desktop login and narrow signup visually reviewed. | Kept; PR #4 merged, issue #3 closed, final evidence status passed |
| APP-003 | [Issue #5](https://github.com/Y-Just-Y/my-app-studio/issues/5); [PR #6](https://github.com/Y-Just-Y/my-app-studio/pull/6); roles.py, admin.html, forbidden.html | Black/Pylint, 98 foundation tests, 18 cumulative contracts and 2 Chromium journeys passed. Isolated admin desktop/mobile and member forbidden page visually reviewed. | Learner chose keep and approved evidence; merged PR #6 |

The instructor's reference branches show possible implementations. They do not
establish this repository's completion or the learner's own reasoning.
