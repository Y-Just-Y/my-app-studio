# Free meeting answers from shared saved context

This is the December 3, 2026 implementation record for
[issue #21](https://github.com/Y-Just-Y/my-app-studio/issues/21), branch
`codex/civic-context-answers`, with [draft PR #22](https://github.com/Y-Just-Y/my-app-studio/pull/22). Derrick asked for useful context when asking what
happened in the latest meeting and chose implementation now. Engineering and
technical checks are AI-assisted; this does not create learner/team evidence or
a new Canvas submission.

## What changes

The [shorter reply update](https://github.com/Y-Just-Y/my-app-studio/issues/26)
puts the saved fact or agenda topic first. In both chat views, **Click to show
evidence** reveals the primary citation and offers the remaining sources when
available. **Saved excerpts** opens longer source wording when supplied.
Try **“When and where was the November 24 council meeting scheduled?”** followed
by **“What about towing?”** The answer identifies ordinance 26-1443 and uses the
agenda stage documented for that meeting date. A caveat explains what the listing
can establish.

The live towing reply went from 590 to 211 characters while keeping the same
agenda citation. A question about whether the ordinance passed still returned
insufficient evidence. The signed-in prompt asks for a direct answer in two or
three sentences by default, with more detail when requested or needed for
accuracy. See [PR #27](https://github.com/Y-Just-Y/my-app-studio/pull/27) and the
[hosted check](checks/concise-civic-hosted-2026-12-03.json).

Ask **“What happened in the latest council meeting?”** in the free chatbot.
The answer identifies the latest past *saved listing*, its schedule/publication
fields, selected agenda topics, file numbers and documented agenda stages.
Relevant saved excerpts supply additional detail. The meeting profile and chat
use the same public context builder; neither scrapes the other page's HTML.

After a meeting answer, **“What about accessibility?”** searches that meeting's
selected linked records. A visible meeting link shows the context, and **Clear**
removes it. Opening a current meeting/source profile can seed that same reference.
An unavailable old citation does not seed current context. A new explicit meeting
date or latest/next selector overrides a previous reference, including short
follow-ups such as “What about November 5?” and “What about the next one?”
Unqualified “this meeting” summary/location questions retain the selected profile,
including an older meeting. Context remembers a meeting; use a file number or
topic to identify an agenda item.
An ambiguous or missing date asks for clarification instead of repeating the old
meeting. Supported unrelated
weather, Census or explicit introduced-budget questions use their own saved data.

Both modes can send the question with a public meeting ID and positive source
version. Paid requests bind their meeting reference to the request token.

## Ask about a date

Type **“what 12/2/26 meeting about”** in the widget or on the full Ask Newark
page. In US month/day order, `12/2/26`, `12/02/2026` and `12-2-26` select
the same day as `2026-12-02` and “December 2, 2026.” Two-digit years mean 2000–2099.
A new date switches the conversation to that meeting. The widget’s **Full view**
link carries the answer, citations and selected meeting into the full page.

For December 2, the selected agenda includes file **26-1538** on private
roadways and addresses for 911 and file **26-1613** on a redevelopment plan
for Block 5090. The free answer follows links from the meeting to its saved
agenda items and cites the passages it used. A vote, a speaker or a final
decision needs additional evidence specific to that claim.
[December 2 meeting profile](https://civic.lwdgyasteri.com/meetings/newark-meeting-302237)

On December 8, 28 free chat checks passed against a copy of 22 public source
records and 23 passages. The tests sent actual chat requests with outbound
network access disabled. They covered date spellings, conversation changes,
file and stage citations, speaker evidence, missing dates, weather and budget.
The towing follow-up cited the November 24 towing item and its First Reading.
A December 2 vote question returned insufficient evidence. A separate browser
test opened the widget on another meeting, requested December 2, expanded the
citations in full view and asked about a topic and a possible approval.

## Upcoming council meetings

Ask **“When is the next council meeting?”** for the next scheduled council event.
If a pre-meeting conference or special meeting comes first, the reply also gives
the next regular meeting when a source supports it. Ask **“When is the next
regular council meeting?”** to go straight to that session.

Ask Newark and the homepage use the same schedule lookup. An empty upcoming
agenda feed can still have a corresponding date in the Clerk’s adopted calendar.
The lookup compares scheduled starts in Newark local time and cites the source
for the date. The council rules supply standard times where applicable. A
meeting listing can establish a schedule before an agenda, recording or minutes
are available. Either chat mode can answer a schedule lookup without calling
a model.

The reviewed annual dates cover December 2026 and the adopted 2027 schedule.
The Clerk can issue changes. [2026 calendar](https://www.newarknj.gov/DocumentCenter/View/2682/2026-Municipal-Council-Meeting-CalendarPDF)
· [2027 resolution](https://newark.legistar.com/LegislationDetail.aspx?ID=8327201&GUID=D52D2652-E7E7-45CB-AEB8-4BC55E78E9F4)
· [Council rules](https://www.newarknj.gov/DocumentCenter/View/882/Municipal-Council-Rules-PDF)

## Full view and follow-up questions

**Full view** opens the dedicated Ask Newark page at `/ask`. A private browser
cookie identifies the conversation. The widget and the full page can restore
the earlier turns, source links and draft. Use the conversation’s clear control
to start over.

Ask about Newark, then type **“Can you summarize that?”** or **“Just the key
points, please.”** The assistant uses the answer immediately before the follow-up
and its cited evidence. A weather answer stays about weather, even when a meeting
appeared earlier. Saved-record mode shortens the reply using the existing text.
AI mode uses the configured model and the account’s existing allowance. Both
modes keep the dates and qualifications relevant to the answer.

For a two-turn check, ask **“what 12/2/26 meeting about”**, then **“Can you
summarize that?”** A complete recap covers both ordinance 26-1538 on roadways
and addresses and ordinance 26-1613 on the Block 5090 redevelopment plan.
These saved records support agenda topics. An outcome requires separate evidence.

The free recap keeps each agenda bullet, its file number and any documented
stage while shortening repeated wording. A paid recap asks the model for a
short point with a citation for each agenda file named in the previous answer.
Each file’s citation must come from its own previously cited item. The server
checks the returned points before displaying them. When the sources are a
meeting schedule and its agenda items, the model returns one subject of up to
12 words per file. The site adds each file number, states the meeting date
and evidence limit once, and puts links to the meeting and agenda items in the
evidence panel. A separately cited reading stage can supply additional detail.
Generating the paid recap uses one model request.

While waiting, animated dots accompany a message indicating saved-record search
or AI generation. Reduced-motion settings keep the dots still.

“Who spoke at the November 16, 2026 council meeting?” uses selected statements
from the final public minutes. The notes identify Business Administrator
Eric S. Pennington on page 5 and the City Clerk and six public commenters on
page 9. These entries establish who is documented speaking. They do not quote
those remarks or list everyone who may have spoken. [Official final minutes](https://legistar1.granicus.com/Newark/meetings/2026/11/302234_M_Municipal_Council_26-11-16_Meeting_Minutes.pdf)

Reviewed minutes excerpts are imported by `civic_meeting_speakers.import_reviewed_minutes`.
The import verifies the complete PDF SHA-256, exact event and meeting date and
independently versions each reviewed page. The read path checks the current
meeting version and the linked page before using names. A meeting with no
verified speaker evidence gets an explicit gap. An agenda, attendance list
or recording link alone cannot establish who spoke.

## How the free answer is built

1. Validate CSRF, request size and question scope. Apply the public saved-record
   limits to visitors and members. Signed-in admins can ask unlimited questions
   in this mode.
2. Resolve the date/direction in America/New_York. Latest/last/recent means a past
   saved listing; next/upcoming means a future one. Filter before retaining fifty
   candidate listings, exclude explicitly cancelled directional listings, and
   compare aware instants across daylight-saving folds. A missing/naive start time
   cannot establish whether today's meeting is already past.
3. Read the selected public record, profile fields and up to 25 linked item
   records in one read-only SQLite transaction. Link only by the saved official
   event ID. Select up to three current chunks per record, with a 32,000-byte
   serialized-card limit. This is selected coverage, not a full agenda.
4. Choose an overview or question-relevant saved fields and excerpts. Long legal
   titles use a bounded copied purpose clause or a window around the requested
   words; generic metadata headings are not presented as useful excerpts. Each
   file number appears once, and shortened text carries an ellipsis. Cite actual
   current record chunks used; the computed profile summary is presentation,
   not an additional official source. Unknown topics stay unsupported.
5. Re-read the public context before replying. If its relevant signature/version
   changed, ask the visitor to retry instead of attaching new citations to old
   prose. Old client references also require a fresh question/profile.
6. Show the strongest used source first, with other sources behind **Show more**.

For topical questions, the composer removes question/calendar filler and uses
simple plural normalization. Its lexical score is twice the term overlap with
passage text, plus overlap with title, file number, type and agenda stage. It selects the
best current passage per matching item, up to three distinct items. A copied
purpose/topic window in the initial reply is at most 145 characters, with a
named ordinance section used when it answers the question. **Saved excerpts**
can include up to 300 characters from each cited title and a 240-character
passage excerpt. These are transparent
retrieval and formatting rules, not semantic model reasoning.

Free meeting lookup reads current saved passages directly and does not require a
new query embedding or complete vector coverage. The composer performs bounded
answer assembly after that retrieval. It makes zero
model/embedding calls and cannot provide unrestricted LLM reasoning. The optional
paid mode remains available for flexible interpretation of retrieved public
evidence, with its existing controls.

## How agenda stages are dated

The Newark importer checks the numbered section heading in the same official
meeting agenda. It attaches a reading stage when the item belongs to a single
matching numbered heading that precedes it. Both chat modes use this dated
evidence for agenda stages. They leave the stage unknown when the saved evidence
lacks a reliable match. The source reader labels the feed’s reported matter
status separately because that field can change after the meeting.

The current event-items feed omits the saved towing item for November 24.
Page 4 of the [official agenda](https://legistar1.granicus.com/Newark/meetings/2026/11/302235_A_Municipal_Council_26-11-24_Meeting_Agenda.pdf#page=4)
lists ordinance 26-1443 as item 6F-a under First Reading. The reviewed agenda
page is saved as its own versioned citation and matched by the meeting ID, date,
file number and saved agenda item. This preserves the original passage version
used in the briefing packet. The dated listing establishes the agenda stage.
Any claim about a vote or final passage still needs separate evidence.

## Evidence boundaries

“What happened?” produces useful **saved-record context**. A scheduled time,
agenda marked Final, matter status such as Adopted, or a saved minutes/video link
does not prove what was said, who attended, who voted or which action happened at
that meeting. Exact outcome questions stay unverified until appropriate action,
minutes or transcript evidence is actually imported and checked. Video playback
does not transcribe/index its contents.

No private briefing draft, account/session, review note or user instruction from
a source becomes answer evidence. Source markup and quoted instructions stay
inert. The change does not refresh ETL, buy embeddings, reset usage, alter roles,
resubmit coursework or claim that all feeds are current.

## Where the work lives

| Behavior | Files |
| --- | --- |
| Shared public reader and bounded current chunks | `app/civic_sources.py`, `app/civic_store.py` |
| Date/meeting selection and answer dispatch | `app/civic_free_answers.py`, `app/civic_briefings.py` |
| Pure context/excerpt composer | `app/civic_meeting_answer.py` |
| Versioned public reference fields and request identity | `app/features/civic.py` |
| Visible meeting selection and follow-up questions | `app/static/civic.js`, `app/templates/civic_chat_panel.html` |
| Full view navigation and live pending status | `app/static/civic-widget.js`, `app/static/civic-chat.css` |
| Reviewed speaker citations | `app/civic_meeting_speakers.py`, `app/data/newark-nov16-speakers.json` |
| Synthetic data, privacy and actual browser checks | `tests/test_civic_meeting_answer.py`, `tests/test_civic_free_answers.py`, `tests/browser/test_civic_chat_ui.py` |

## Verification and release

The normal APP-003 check passed on December 3 (final timestamp in the linked receipt):
Black/Pylint, **865 unit/integration checks, 18 cumulative contracts and 41 real
Chromium journeys (924 total)**. The retained result matches the current source
fingerprint. Synthetic cases cover past/future selection, DST, current citations,
changed sources, private-data exclusion, strict reference validation, zero paid
calls and normal free counters; browser cases cover full chat/widget follow-ups,
Clear, source seeding, mobile controls, hostile metadata and paid retry exclusion.

Actual isolated-browser checking used a separate copy of the live public corpus,
with no production accounts or keys. The December 2 listing returned files
26-1538 and 26-1613, their private-roadways/redevelopment purpose clauses and
reported First Reading status. A redevelopment follow-up chose the corresponding
item passage first. Initial real-data checking caught and corrected a repeated
file prefix and an unhelpful generic-heading excerpt before release.

All four live databases were backed up consistently and a separate,
network-disabled restore reproduced every archived table and schema object.
[The local receipt](checks/civic-context-local-2026-12-03.json) records this scope.
Final review also caught and corrected short date/direction follow-ups that
could silently reuse the old meeting; the same date ambiguity policy now applies
to those selectors. Live checking also identified and corrected an unqualified
“this meeting” question replacing an older profile with the newest listing.
The final functional source is **ee1518c4ea836124f30029ea57e7d15b1c976c9b**,
activated at **10:10:52 a.m. Eastern on December 3**. Its Linux image is
`sha256:fd39cc94b0cab729bb0ef2ffbf269f8608bbbb1ac437dce945a41cd472128ce7`.
An isolated, network-disabled image checked 101 shipped source files against Git,
ten public pages, hashed assets, layout persistence and the free-context cases,
including an older profile with a newer listing present. No live runtime was
mounted for that probe.

Actual hosted checks passed **thirteen pages and seventeen hashed assets**.
The live latest answer retained the December 2 roadway/redevelopment purposes;
a short redevelopment follow-up put its actual item first. A short date question
switched to November 24, and a vote question declined to invent an outcome.
After the final context correction, “Summarize this meeting” in the November 24
profile's widget stayed on November 24. Clear and keyboard access to the visible
meeting link were checked. The hosted receipt identifies the initial and final
checked revisions separately.

Every preexisting table row/schema object survived the guarded activation; no
new schema was added. Existing account/draft/usage/admin, proxy, private
environments and timers were retained. Separate before/after restores of all
four databases matched their archived fingerprints without replacing live data.
All three paid-usage tables also stayed identical across deployment and the five
free browser questions; normal free counters were retained. **Zero model or
embedding calls** were made for this extension.

[Linux CI passed on the functional release](https://github.com/Y-Just-Y/my-app-studio/actions/runs/47134865517).
Windows CI is still unverified; earlier Windows runs stalled/cancelled, and this
PR remains a draft. Documentation commits can start later CI runs and do not
change the deployed functional bytes. The existing partial vector coverage,
upstream check failures and missing minutes/transcripts remain explicit limits.
See the [sanitized hosted receipt](checks/civic-context-hosted-2026-12-03.json).
Earlier verification stays historical in the
[widgets/source guide](civic-widgets-and-sources.md).

The first live overview check shows the December 2 agenda context and its free
mode. The final profile control check shows the older meeting selection after
its corrected answer.

![Live free meeting overview](checks/images/civic-context-summary-2026-12-03.jpg)

![Live widget retaining its selected older meeting](checks/images/civic-context-controls-2026-12-03.jpg)
