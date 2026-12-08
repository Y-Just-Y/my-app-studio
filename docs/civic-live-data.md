# Civic public-data dashboard

The homepage replaces pending cards with dated public readings, selected council
records, the next listed meeting and a Newark weather clock. This is AI-assisted
implementation and verification requested by Derrick; human peer review,
teammate contributions and coursework submission remain separate.

## Homepage briefing

The masthead features Newark City Hall on Broad Street. Civic serves two
optimized sizes of the August 2024 photograph locally. The credit links to
SussexBrancher's original and its CC0 dedication. [Photo on Wikimedia Commons](https://commons.wikimedia.org/wiki/File:City_hall_of_Newark,_New_Jersey.jpg)

The opening panel shows the Newark clock, the latest saved weather model reading
and the council's webcast or schedule status. A fresh explicit live marker on
[Newark's Granicus listing](https://newark.granicus.com/ViewPublisher.php?view_id=2)
is required for the live state. The public-data worker checks that listing on the
existing five-minute schedule. The separate local cache expires after 12 minutes.
The date and time of a meeting never establish whether it is in progress.

A confirmed live meeting briefly pulses its status dot. Scheduled meetings
keep a steady marker. Visitors who enable Reduce Motion see the photo, status
and section rules in their final positions, and Ask Newark opens immediately.

The [Legistar status checker](https://civic.lwdgyasteri.com/#legistar-status) at the
bottom of the homepage shows whether Civic’s worker could open Newark’s public
calendar and when it last checked. The worker checks the calendar page on its
five-minute schedule. A city response that restricts the checker gets its own
**Check blocked** status. After 12 minutes without a fresh observation the display
reads **Check overdue**. The public API exposes the same timestamp and label in
`legistar_status`. Agenda-import freshness is measured separately.

Ask Newark and the dashboard use the same council schedule. They select the earliest
upcoming event across saved meeting listings and the reviewed annual calendar. A
date-specific change or cancellation overrides a matching annual slot. Requests
for the next regular meeting skip pre-meeting conferences. Calendar coverage begins
with the Clerk’s December 2026 dates and continues through the last listed 2027 event.
[2026 municipal calendar](https://www.newarknj.gov/DocumentCenter/View/2682/2026-Municipal-Council-Meeting-CalendarPDF) ·
[Adopted 2027 schedule](https://newark.legistar.com/LegislationDetail.aspx?ID=8327201&GUID=D52D2652-E7E7-45CB-AEB8-4BC55E78E9F4)

Times from the annual calendar follow the council’s standard start times where the
rules apply. An exceptional date with an unconfirmed time stays visible on the day
of the event. A pre-meeting conference defaults to City Hall unless a meeting-specific
listing identifies its room. [Municipal Council Rules, sections II–IV](https://www.newarknj.gov/DocumentCenter/View/882/Municipal-Council-Rules-PDF)

The opening source cards cover New Street housing, Clinton Heights and towing.
Each uses an exact saved record version and links to the original publisher.
An Ask Newark shortcut opens the conversation with an editable suggested
question. The visitor sends it separately. Existing unsent text is preserved.
Signed-in users can arrange dashboard sections below the dashboard grid.

## Sources and update schedule

| Card | Publisher and definition | Our check interval | Publisher timing |
| --- | --- | --- | --- |
| U.S. debt | [Treasury Debt to the Penny](https://fiscaldata.treasury.gov/datasets/debt-to-the-penny/debt-to-the-penny): gross federal debt in USD, with exact public/intragovernmental components | Hourly | Business-day releases containing prior-business-day values |
| World government debt | [IMF WEO](https://data.imf.org/en/datasets/IMF.RES:WEO), exact DataMapper `GGXWDG_NGDP/WEOWORLD` series: general-government gross debt as % GDP, excluding private-sector debt | Weekly | April/October WEO releases with annual estimates and projections |
| City comparisons | [Census ACS 1-year subject tables](https://www.census.gov/data/developers/data-sets/acs-1year.html): Newark, Jersey City and Paterson population, median household income and poverty | Daily | Annual survey release; 2025 data released October 29, 2026 |
| Weather | [Open-Meteo](https://open-meteo.com/en/docs): Newark model conditions and next three full days, °F/mph/inches | Every 15 minutes | Current fields use 15-minute model time steps; upstream models update at different intervals |
| Council coverage | [Newark Legistar API](https://webapi.legistar.com/v1/newark/events), Municipal Council only | Hourly | When the City changes the records |

Automatic checks fetch the latest available readings. A daily or annual dataset
does not become a second-by-second observation. Treasury amounts are not
interpolated into a moving counter. World government debt is neither an
all-sector world debt dollar amount nor the sum of displayed countries.

The intervals are minimum elapsed times, inspected by a five-minute scheduler
with up to 20 seconds of jitter. A due check can therefore occur about five
minutes later; weather normally checks about every 15–20 minutes. Browser
polling is independent and does not speed up a publisher's releases.

Census uses the same annual vintage for all three cities, with published
90%-confidence margins of error and Census annotations. Missing/suppressed
values are not zero. Income is in that year's inflation-adjusted dollars;
the poverty denominator is people for whom poverty status is determined.
Survey estimates are not a current population headcount or a city ranking.

Council refresh keeps five recent meeting records with two selected linked
agenda records, plus up to three upcoming meetings within 90 days and two
selected items for the first upcoming meeting. Today's overlap is deduplicated.
The importer completes both feeds before one transactional upsert. It does not
delete older sources or infer a cancellation from absence in a later response.
Explicit canceled events are excluded from the next-meeting selection; a
countdown requires a supplied, validated time in America/New_York. An agenda
listing does not establish a vote, final adoption or actual meeting occurrence.

The existing introduced-budget extract remains reviewed, dated 2026 and labeled
**adoption not verified**. The separate nightly budget check preserves the prior
extract on failure; a changed scan needs review. There is no verified adopted
budget or live-spending feed in this release.

## ETL, storage and privacy

`civic_live_refresh.py` calls fixed providers, validates units, dates, geography,
numeric ranges and source identity, then atomically replaces the allowlisted
public `runtime/civic-live.json` cache. Decimal amounts remain strings until
display formatting. Providers fail independently: a failed check retains the
last successful payload and fetch date, records a safe error and attempt time,
and displays a warning. Stale thresholds are separate from check intervals.

Council records additionally use existing versioned `civic_sources`, paragraph
chunks and FTS5. Private accounts and briefing drafts remain in separate SQLite
files. Economic and weather cache readings are **not** added to the RAG corpus;
the chatbot remains focused on Newark public records. Automatic imports make
zero embedding/model requests. New or changed chunks can be found lexically;
their compatible semantic vectors require the existing explicit paid indexing
step. Earlier vector coverage must not be presented as complete current coverage.

`GET /api/civic/live` returns only normalized public fields and fixed source
links. `GET /live-dashboard` returns the corresponding escaped HTML fragment.
Both are read-only, `no-store` responses with the existing strict same-origin
CSP. Neither route reads credentials, calls a provider, runs a model nor starts
an import. The browser polls the HTML fragment every minute while visible and
avoids replacing a section containing keyboard focus.

The clock calibrates server UTC against monotonic elapsed time and formats
America/New_York, including daylight saving changes. Original CSS/SVG scenes
follow the saved condition code: sun, moon, clouds, rain, snow, fog or storm.
They use no Samsung artwork or assets. Reduced motion stops decorative movement;
a stale/failed weather update pauses its animation and retains the saved values.
The clock continues independently. A three-day forecast is a prediction, not
an observation or alert service.

Open-Meteo's software is open source; its public weather API is free for this
noncommercial student site without a key. Weather data uses
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) attribution displayed
on the card. The planned 96 weather requests per day are below its published
[free noncommercial limits](https://open-meteo.com/en/pricing).

## Local configuration and checks

Request/activate a free [Census key](https://api.census.gov/data/key_signup.html),
then enter it only at the hidden prompt:

```sh
./.venv/bin/python civic_census_setup.py
./.venv/bin/python civic_live_refresh.py --force
```

The helper writes only private `runtime/census.env` (0600), outside Git; it does
not modify OpenAI configuration. A selected refresh can use `--source weather`
or another fixed provider ID. The CLI emits safe public status and dates, never
keyed URLs or exception text. Public page visits never require this key.

Normal full verification passed on November 30, 2026 Eastern: Black/Pylint,
492 unit/integration tests, 18 APP-003 contracts and five real Chromium journeys
(515 total). Provider failures are simulated in isolated tests, not induced
against public services. The new browser journey exercises five weather scenes,
actual animation and clock movement, reduced motion, a failed-refresh saved
reading and desktop/mobile sizing with the original CSP. Separate live imports
verified all five providers, including the privately entered Census key, without
any OpenAI or embedding requests. These bounded checks do not establish general
source accuracy, accessibility certification or human peer approval.

## Hosted result · November 30, 2026 Eastern

Source `c621fa0` activated at 11:48 p.m. Eastern after
[Linux/Windows CI](https://github.com/Y-Just-Y/my-app-studio/actions/runs/46577815954)
passed. Linux ran 515 checks; Windows ran 513 and skipped two OS-dependent
symlink cases. Windows initially exposed an oversized automatic pytest case
label; a short explicit label fixed it without reducing the tested payload or
assertions. [Draft PR #14](https://github.com/Y-Just-Y/my-app-studio/pull/14) remains
unmerged, stacked on the briefing branch.

All five actual feeds returned `ok` over HTTPS. Treasury's latest saved date was
November 27, 2026; the world government ratio was the 2025 estimate, 94.0% of GDP,
with the 2026 projection separately shown. The city comparison used 2025 ACS.
Weather's 11:45 p.m. model reading was 39.6°F with a clear-night scene. These
are dated examples, not current-value promises. The next listed meeting was
December 2 at 12:30 p.m. Eastern, Council Chamber, subject to official changes.

The corpus grew from 16 to 19 sources (20 chunks); the prior source versions,
11 vector entries, reviewed budget rows and private database fingerprints were
preserved. A public source-search request found the new December meeting.
Compatible semantic coverage is 11/20; automatic imports do not spend embedding
credit to complete it. The app-only recreation retained the cache and private
data. At 11:50 p.m., a real systemd-triggered run completed successfully and
skipped all five providers because their minimum intervals had not elapsed.

Four-database backups before and after activation were restored into separate,
network-disabled temporary files: integrity and every table fingerprint
matched. The proxy configuration/start time and existing nightly budget timer
were preserved. Public HTTP checks verified the dashboard, JSON/HTML reads,
briefings, chatbot, research, assets and portfolio. An anonymous briefing create
remained 401; a public refresh POST remained 405. This release made zero model
or embedding requests and introduced no paid service.

See [the local receipt](checks/civic-live-local-2026-11-30.json),
[hosted receipt](checks/civic-live-hosted-2026-11-30.json),
[host operations](../deploy/civic/live-data/README.md) and
[issue #13](https://github.com/Y-Just-Y/my-app-studio/issues/13).
