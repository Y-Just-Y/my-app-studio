# Ask Newark’s knowledge graph

December 8, 2026. Civic connects saved council agenda entries, meetings and dated
stage evidence using the identities supplied by Legistar. A graph edge answers
a specific question about the records, such as which meeting lists an ordinance.
The linked passages give the reader a way to check the answer.

## Research and design choice

| Source | Method | Civic’s use |
| --- | --- | --- |
| [Edge et al., From Local to Global](https://arxiv.org/abs/2404.16130) | GraphRAG builds an entity graph and community summaries for questions across a corpus. | The graph idea helps organize evidence. Civic’s first questions target exact files and dates, so they can use the city’s identifiers directly. |
| [Jiménez Gutiérrez et al., HippoRAG](https://arxiv.org/abs/2405.14831) | Personalized PageRank scores related passages for multi-hop retrieval. | Civic follows a small set of typed relationships that can be verified against the underlying records. |
| [Zhu et al., KG²RAG](https://arxiv.org/abs/2502.06864) | Semantic search produces seed passages. A graph adds connected passages and helps organize them. | Paid Ask Newark keeps its existing ranking and can add a bounded set of connected meeting, item and stage passages. |
| [Legistar event and item schema](https://webapi.legistar.com/Help/Api/GET-v1-Client-Events-EventId_EventItems_AgendaNote_MinutesNote_EventItemAttachments) | Events and event items provide event, matter and file identities. | Exact matches give each relation a public provenance trail. |
| [SQLite graph query documentation](https://www.sqlite.org/lang_with.html#queries_against_a_graph) | SQLite supports graph-style queries over relations. | Civic uses bounded lookups on the current public source tables for its fixed relationship paths. |

The papers evaluate different models and datasets. Their published gains do not
measure Civic’s retrieval or answer quality.

## Data model

```mermaid
flowchart LR
    F["File 26-1443"] --> A["Dated agenda occurrence"]
    A -->|listed_at| M["Nov 24 council meeting"]
    A -->|stage_documented_by| S["First Reading · official agenda p. 4"]
    A -. same_matter when both official IDs agree .-> B["Another saved occurrence, if available"]
```

- `listed_at` requires a matching official event ID and meeting date. Each side
  resolves to a current versioned passage.
- `same_matter` connects occurrences in different events only when both records
  share the official matter ID and file number. A file that maps to conflicting
  matter IDs is ambiguous.
- `stage_documented_by` links an occurrence to its independently versioned agenda
  evidence using its parent item, event ID, date and file number. Imported
  occurrences may also carry a stage verified directly from their agenda heading.
  A later reported matter status never supplies a historical agenda stage.

The graph is derived from the existing SQLite source and chunk tables at read
time. Updates and version changes use the same ETL path. Graph reads add no
database service, model calls or embedding calls.

## Query paths

For a question such as **“What was the 12/2/26 meeting about?”**, free mode
first resolves the day to a meeting. It then walks from the meeting to its
agenda entries in the same SQLite read snapshot used by the meeting profile.
A conflicting item date excludes that entry. Older entries with only a matching
official event ID can supply a topic. A historical stage needs dated evidence.
The reply cites the current meeting and the agenda passages it actually used.

1. Free exact-file questions use a bounded current SQLite snapshot. Up to three
   dated appearances are displayed with source citations. When a comparison
   question has a selected date or meeting, the response stays on that meeting.
2. Paid records or meeting retrieval can expand its search or meeting context
   through explicit file matches and linked agenda evidence. Relationship labels
   accompany the relevant passages. The existing validation checks current
   citations and keeps context limits and provider allowances in place.
3. Partial coverage, absent matches and conflicts stay visible. The graph
   answers questions about agenda listings. Votes and final passage require
   outcome evidence.

## Checks

Try **Which meetings listed ordinance 26-1443?** and open its stage citation.
The saved Newark evidence for November 24 lists First Reading, item 6F-a.
[Official agenda, page 4](https://legistar1.granicus.com/Newark/meetings/2026/11/302235_A_Municipal_Council_26-11-24_Meeting_Agenda.pdf#page=4)

On December 8, the prior hosted free mode returned insufficient evidence on
that exact question. The new graph uses the ordinance and meeting IDs already
present in the saved corpus. The comparison checks one capability on one
question.

The graph fixture contains two appearances of the same matter. One has dated
stage evidence, and the other carries a later matter status with no dated stage.
Checks cover both appearances, exact meeting selection, the case where date and
event ID disagree, conflicting matter IDs, a missing file, a replaced stage
source and the expansion limit. Run
`./.venv/bin/python -m pytest -q tests/test_civic_graph.py tests/test_civic_free_answers.py tests/test_civic_assistant.py`
to repeat the targeted checks.

## Hosted results · December 8, 2026

The same question, **Which meetings listed ordinance 26-1443?**, was submitted
through Ask Newark before and after deployment.

| Mode | Observed result |
| --- | --- |
| Prior free mode | Insufficient evidence, zero citations. |
| Free with the graph | November 24, 2026, First Reading, item 6F-a. It cited the saved agenda item, meeting and dated stage. No model or embedding call. |
| Signed-in AI | The same date, item number and stage, with the same three citations. The existing plan-and-answer flow used two responses and one query embedding, accounting for 5,732 tokens. |

The free check also declined to give a meeting for an unknown file and declined
to infer final passage from a listing. Black, Pylint, 891 application tests,
18 contracts and 43 Chromium journeys passed on shipped source `fbbe19b`.
This check measures the exact-file lookup and its citations on a limited saved
collection. [Live research and explanation](https://civic.lwdgyasteri.com/research#research-knowledge-graph)
