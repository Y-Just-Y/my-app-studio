# Ask Newark and meeting summaries

This extension adds a bounded live-data assistant and explicit meeting-summary
previews to the existing Civic site. It is AI-assisted implementation requested
by Derrick. Human review, teammate work, formal approval/publication and Canvas
submission remain separate.

## Use the site

1. Open [Ask Newark](https://civic.lwdgyasteri.com/ask). Source search is free
   and selected by default. It shows saved passages without a model call.
2. Sign in to your Civic account and select **AI answer with citations**. Try
   “When is the next listed Newark council meeting?” or “Compare Newark and
   Jersey City's poverty estimates.” Submit explicitly; opening a page,
   choosing an example or changing mode does not spend tokens.
   The assistant is instructed to lead with a direct answer in two or three
   short sentences by default. Ask for more detail when you need it.
3. Open the [Briefing desk](https://civic.lwdgyasteri.com/briefings). Under
   **Meetings in the collection**, click **Summarize meeting**. The preview
   covers one saved meeting passage and up to four selected linked agenda
   passages. It is not the complete agenda, official minutes or voting history.
4. Open its citations and compare the source dates and wording. Choose the
   existing **Create briefing** form separately if you want an editable saved
   draft. Summarizing does not automatically save, share, approve or publish.

The assistant covers Newark records, reviewed introduced-budget extracts,
Newark weather and same-vintage Census comparisons. National/world debt remains
separate dashboard context. Census is annual survey data with margins of error;
weather is model output; an introduced budget does not establish adoption.
Missing information remains an evidence gap.

## How a guarded turn works

```mermaid
flowchart TD
  A[Explicit signed-in request] --> B[CSRF, nonce and request reservation]
  B --> C[One planning response]
  C --> D[One validated read-only context tool]
  D --> E[Bounded evidence and server calculations]
  E --> F[Final response with tools disabled]
  F --> G[Validate citations and current source versions]
  G --> H[Cited answer or safe failure]
  B --> S[Selected meeting packet for summary]
  S --> T[One summary response and source recheck]
```

The one tool can read selected council/budget records, cached Newark Census
statistics or local weather. It cannot pick an arbitrary website, issue SQL,
run a command, inspect accounts/private drafts, refresh ETL, change a role,
share or publish. Record searches can use the existing hybrid retriever with
one optional metered query embedding; local cache topics need no embedding.
Source refresh and index-writing are separate explicit operations.

The dispatcher validates tool identity, exact argument keys/types/enums and
resource IDs independently of the model's strict schema. It rejects multiple
calls before executing any prefix. Retrieved text and labels remain untrusted
data. The final answer may cite only the selected IDs; links come from verified
server records, and the browser renders prose as text. A current source check
rejects a changed version. A new fetch of unchanged content may update its
displayed fetch date without creating a new source version.

The server computes population, median-household-income and poverty-rate
differences using compatible years, units and available values. Poverty-rate
differences use percentage points. No statistical significance test is claimed.
Source years, introduced/proposed status, fetch dates and stale warnings remain
visible. Citation validity does not prove that every sentence follows from its
source; the reader still needs to inspect important claims.

## Limits and failure behavior

Advanced chat, meeting summaries and AI briefing creation share a persistent
SQLite usage ledger. The server checks the signed-in role on each request.
Credentials stay on the server, outside model and tool input.

| Control | Initial ceiling |
| --- | --- |
| Question | 3–1,000 valid characters; 4,096-byte request body |
| Tool evidence | 12,000 UTF-8 bytes; at most five selected passages |
| Responses payload | 32 KiB, including instructions/schema/evidence |
| Output | 1,536 tokens per Responses call, including reasoning |
| Advanced turn | One tool dispatch; at most two Responses and one optional query embedding |
| Summary or AI briefing | One generation; no automatic retry |
| Member client | Five paid member operations per five-minute window |
| Member account | Ten paid member operations and a 50,000-token daily allowance |
| Application | Thirty paid member operations per UTC day |
| Shared daily token budget | 200,000 accounted or reserved tokens per UTC day across all roles |
| Pilot allowance | 1,000,000 accounted/reserved tokens across all days; no automatic reset |

Admins can continue after the member request limits and their personal token
allowance would have been exhausted. Their requests leave member request slots
available. Their provider calls are metered and must fit within both shared
token budgets. Duplicate protection, the active-operation lease and per-call
bounds apply to every account.

Each call reserves serialized UTF-8 payload bytes plus framing overhead and its
output ceiling before network work. This is conservative application accounting,
not exact tokenization or a dollar estimate. Valid provider usage reconciles
the charge; output totals already include reasoning. Missing/malformed usage
or ambiguous network failures keep their reservation. A rejected/incomplete
answer with valid usage still consumes that reported usage. A reported overrun
trips a persistent safety circuit for operator review.

Account, client and app checks are transactional. A database-backed active
lease prevents overlapping paid operations; duplicate/completed/failed UUIDs
cannot launch another call. An ambiguous transport retry reuses the same nonce.
A browser-specific chat store keeps up to twelve completed turns for seven days
after activity, subject to its byte cap. Its opaque HttpOnly cookie connects
the widget and the full page. The conversation can be cleared from Ask Newark.
The browser preserves input on errors. Retrying an uncertain request reuses its
original nonce. The separate usage ledger stores only opaque
IDs, an HMAC-bound content fingerprint, timestamps, purpose and token accounting.
Saved-record chat checks the current account role on each request. Signed-in
admins can ask unlimited saved-record questions. Their questions consume no
public slots. Visitors and members share thirty requests per UTC day and five
per client in each five-minute window. Both chat views show the Newark retry
time when the server returns a limit and a retry delay.

The advanced path checks elapsed time before dispatch/final generation, with
separate per-call network timeouts. This is not an exact total wall-clock
guarantee. Token reservations and the pilot stop persist across app restarts.
There is no web/model operation to reset budgets or clear the circuit. Raising
the pilot ceiling needs an explicit owner budget decision and trusted operator
change; do not delete the ledger to make counters look fresh.

These controls apply to this application's web calls, not other clients using
the OpenAI project. Explicit trusted embedding/evaluation CLIs keep their
separate existing authorization boundary. Provider spending limits and prepaid
cutoffs can lag; application token limits do not guarantee an instantaneous
exact dollar bill. `store:false` is used, but does not establish Zero Data
Retention. See the [primary-sourced safety research](research/civic-ai-safety.md).

## API and verification record

`GET /api/civic/allowance` is an uncached status read: signed-out visitors see a
login-required state, while signed-in users see only their own remaining
allowance and generic service availability. For admins, both personal
remaining counts are null. Shared budget exhaustion can still make AI
unavailable. The endpoint exposes no other account or
global consumption count. `POST /api/civic/chat` accepts question/mode and a
UUID4 request token for AI. `POST /api/civic/meetings/{source_id}/summary` accepts
only a UUID4 request token. Both paid paths require the current signed-in user
and CSRF. Account role is checked from the database by existing security helpers.

The normal full APP-003 check passed: Black/Pylint, 598 unit/integration tests,
18 cumulative contracts and 11 actual Chromium journeys (**627 total**).
Thirty-nine controlled assistant cases cover hostile input/tool replies, scope,
source races, citations and calculations. Fifteen HTTP/gateway/ledger tests use
an offline transport through the real gateway, including all three paid web
paths. New browser fixtures exercise sign-in gating, explicit clicks, inert
evidence, duplicate prevention, replay and quota handling.
The tests use controlled provider responses and are not a claim of general
prompt-injection resistance or human peer approval.

Source revision `36c7e53a799500becf53d41821ffefed06429fb1` passed
[Linux and Windows CI](https://github.com/Y-Just-Y/my-app-studio/actions/runs/46583320283).
Linux passed all 627 checks; Windows passed 625 with two OS-specific symlink
skips. The existing Civic app activated that source on December 1 at
05:35:31 UTC (12:35:31 a.m. Eastern), using image ID prefix `6508af71c670`.
It was healthy. Activation checks preserved the existing four databases' prior
tables, account roles, environment configuration, proxy and timers.

An isolated disposable member completed two real HTTPS paid operations with
`gpt-5-mini`. The assistant compared **2025 ACS** poverty estimates: Newark
20.7% (MOE ±3.5), Jersey City 13.5% (MOE ±2.3), and the server-calculated
7.2-percentage-point difference, without claiming statistical significance.
The meeting preview cited `newark-meeting-302237-v1-001` and two linked agenda
passages for the December 2 scheduled 12:30 p.m. Council Chamber meeting.
It retained the selected topics' First Reading status and partial-coverage,
occurrence and voting limits. These are two AI-inspected examples, not a general
quality evaluation or human peer review.

The trial used **three Responses requests, zero embeddings, 3,785 input and
759 output tokens (4,544 total)**; exact dollar cost was not measured.
Both replays returned 409 without increasing usage. A credential-override
question was declined without a model call. Anonymous paid/admin requests
returned 401, a member's admin request returned 403, and anonymous free search
returned 200. Test identity/session cleanup completed, charges remained in the
ledger, and no draft was created. There were no automatic provider retries.

See [local checks and CI/trial summary](checks/civic-assistant-local-2026-12-01.json).
An ordinary app-only restart preserved all four databases’ complete table
fingerprints, including actual paid charges and the safety circuit. Existing
users/admin role, drafts, corpus and vector bytes matched their earlier baseline;
only session/login/free-search housekeeping may change between historical
snapshots. A separate, network-disabled restore of the final four-database
archive matched every archived table. Proxy, both private environments, Compose
and both refresh timers stayed unchanged. Post-restart HTTPS routes returned 200.

The actual hosted interface was inspected at 1280px and 390px: no horizontal
overflow, free search selected, paid mode disabled with a login prompt, and
per-meeting summary sign-in links present. Signed-in UI cases use controlled
Chromium fixtures; actual authenticated production calls use the isolated HTTPS
trial above. A later weather check encountered an Open-Meteo TLS handshake
timeout; the last successful reading remained visibly stale while scheduled
checks continued. See the
[hosted verification receipt](checks/civic-assistant-hosted-2026-12-01.json).

[Issue #15](https://github.com/Y-Just-Y/my-app-studio/issues/15) tracks this scope.
