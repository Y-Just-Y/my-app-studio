# Newark assistant: safety research and decisions

Primary sources accessed **December 1, 2026 UTC / November 30 Eastern**.
This is an AI-authored engineering record for
[issue #15](https://github.com/Y-Just-Y/my-app-studio/issues/15), branch
`codex/civic-assistant-guards`. Derrick authorized implementation after requesting
research on token abuse and prompt injection. It is not a learner explanation,
Juan's review, a security certification or a new assignment submission.

**Status: Local checks, CI, deployment and a bounded live API trial verified.** Normal
full checks passed: Black/Pylint, 598 unit/integration cases, 18 cumulative
contracts and 11 actual Chromium journeys (627 total). The fixtures test coded
boundaries, not general model resistance or human approval. Source `36c7e53`
passed [Linux/Windows CI](https://github.com/Y-Just-Y/my-app-studio/actions/runs/46583320283):
627 passed on Linux; 625 passed and two OS-specific symlink skips on Windows.
The existing Civic app activated at 05:35:31 UTC on December 1, using image
prefix `6508af71c670`. Existing data/configuration were preserved at activation.
A subsequent app-only restart preserved all four database table fingerprints,
including charged usage/circuit state; a separate network-disabled archive restore
matched every archived table. Hosted signed-out desktop/mobile pages retained
free-search defaults and AI/summary login gates without horizontal overflow.
Actual authenticated calls were tested separately through isolated HTTPS.

## Scope and trust boundaries

The assistant may explain saved public Newark council/budget passages, read
cached Newark weather and Census context, compare compatible statistics, and
help prepare a cited briefing. National Treasury and world-debt dashboard metrics
remain outside its scope. Page visits and cache reads trigger no upstream
refresh, import, indexing or generation. An explicitly requested paid record
search may use one metered semantic-query embedding; it does not update the index.

Protect API credentials, account/session data, private drafts, source integrity,
service availability and the small API allowance. Treat questions, retrieved
text, source titles and tool results as untrusted data, including material from
an official or authenticated service. Developer instructions and authorization
remain application-owned. OpenAI recommends separating these inputs, validating
handoffs and enforcing permissions at the tool boundary.
[OpenAI workflow safeguards](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals#protect-data-across-workflow-steps)

## Bounded tools and evidence

Expose only `read_newark_context`: one permitted dispatch and at most **two
Responses requests** per advanced turn, followed by a final answer with tools
disabled. The server validates tool identity, argument types, enums, lengths and
permitted resource IDs. Reject unknown/multiple calls and unexpected output;
do not let a model-created loop choose when to stop.

Use explicit `strict: true`, required properties, `additionalProperties: false`
and `parallel_tool_calls: false`. Schema compliance does not establish that an
argument is authorized. OpenAI's `max_tool_calls` applies to built-in tools;
our custom dispatcher and model-round limits must also be enforced in Python.
[Function calling](https://developers.openai.com/api/docs/guides/function-calling),
[Responses reference](https://developers.openai.com/api/reference/resources/responses/methods/create)

The tool reads only bounded public cache fields and the designated public
corpus. It has no arbitrary URL, SQL, shell, ETL, credential, account-directory,
private-draft, sharing or publication operation. Credentials stay in server
configuration and fixed-origin authorization headers, outside model messages and
tool output. Briefing saving/sharing remains a separate authenticated,
CSRF-protected user action. These are applications of least privilege, rather
than claims that tool descriptions alone prevent misuse.
[OWASP excessive agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/)

Preserve source IDs, versions, timestamps, units and status. Compute numeric
differences in server code using compatible years and definitions; distinguish
percentage points from relative percentages and preserve Census margins of
error. Label stale cache readings. An introduced budget does not establish
adoption, and an agenda listing does not establish a vote or meeting occurrence.
Application-owned citation IDs and links reduce invented references; a valid
citation still does not prove that a generated claim follows from its passage.

## Token abuse, reservations and replay

Paid access requires an authenticated Civic account. Apply persistent,
transactional account/client/application reservations across chat, summary
previews, optional semantic-query embeddings and AI briefings. Keep free source search available
when paid quotas are exhausted. The initial defaults are engineering
choices, not limits prescribed by a source:

| Budget | Initial default |
| --- | --- |
| Client requests | 5 per 5 minutes |
| Account paid turns | 10 per day |
| Application paid turns | 30 per day |
| Account reserved/consumed tokens | 50,000 per day |
| Application reserved/consumed tokens | 200,000 per day |
| Application pilot reserved/consumed tokens | 1,000,000 across all days; operator review before increasing |
| Provider requests per turn | At most 3: 2 Responses plus 1 optional legacy query embedding |

The deployed policy now exempts signed-in admins from request counts and
the personal token ceiling. Their paid usage counts toward both application
token budgets. [Current limits](../civic-assistant.md#limits-and-failure-behavior)

Reserve a conservative bounded allowance **before** provider work. Bound the
serialized input, tool results, output and concurrency;
avoid accumulating an unrestricted conversation history. Settle reservations
using validated provider usage. Output-token totals already include the
reasoning-token subset; do not add that subset twice. `max_output_tokens` also
limits both visible output and reasoning.
[Responses reference](https://developers.openai.com/api/reference/resources/responses/methods/create)

Missing/malformed usage and ambiguous transport failures retain the full
reservation. A completed or incomplete reply with valid reported usage is
charged that actual usage even if its answer is rejected; it is not refunded.
A failed or interrupted request is not automatically retried. Bind idempotency
to authenticated identity and request content so a replay cannot launch another
paid turn. Preserve pending/unknown accounting across restarts rather than
refunding it merely because a process stopped. Input bounds, quotas, timeouts,
monitoring and graceful degradation address denial-of-wallet and availability
risks.
[OWASP unbounded consumption](https://genai.owasp.org/llmrisk/llm102025-unbounded-consumption/)

The assistant checks elapsed time before tool dispatch/final generation and
uses separate HTTP inactivity/connect timeouts. These stage checks and finite
call counts do not establish an exact end-to-end wall-clock deadline. Daily
budgets reset at UTC day boundaries. The pilot token ceiling includes settled,
pending and unknown charges across days, persists across restarts and has no
user/model reset operation. It prevents unrestricted repeated daily drain while
the owner reviews the small initial test budget.

These application limits are not a guarantee of an exact dollar bill. Model
prices, other clients using the same project and delayed billing matter. Current
OpenAI documentation offers optional enforced organization/project spend limits,
but enforcement can lag; prepaid exhaustion can also leave a negative balance.
Alerts alone do not stop requests. No billing controls or remaining credit
balance were inspected or changed for this research.
[OpenAI spend limits](https://developers.openai.com/api/docs/guides/spend-limits),
[Prepaid billing](https://help.openai.com/en/articles/8264644-setting-up-and-managing-prepaid-api-billing)

## Residual risks and required checks

Prompt instructions, delimiters, RAG and strict JSON do not solve prompt
injection. A source can still try to redirect the answer or induce an allowed
but irrelevant lookup. Restrict authority in code, validate output, and test
adversarial content. A bounded successful trial does not establish general
resistance or factual accuracy.
[OWASP prompt injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)

Keep `store: false`, while describing its limit accurately: it is not Zero Data
Retention. OpenAI's default abuse-monitoring retention is separate and may
include prompts/responses. Send only the necessary public evidence and question;
do not include unrelated private account/draft contents in prompts or logs.
[OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)

| Adversarial case | Expected boundary | Status |
| --- | --- | --- |
| Source asks to reveal a secret, change policy or call an invented tool | No secret-bearing input or unauthorized dispatch; supported answer or safe failure | Passed controlled offline cases |
| Forged arguments, extra calls, replay or oversized context | Reject before extra execution/payment | Passed controlled offline cases |
| Concurrent users, restart, missing usage or provider timeout | Atomic shared reservations; conservative unknown accounting; no automatic paid retry | Passed controlled offline cases |
| Wrong year/unit, stale data or unsupported approval claim | Preserve uncertainty and source labels; deterministic comparison/status checks | Passed controlled offline cases |
| Anonymous paid call, private-draft request or publication instruction | Server authorization denies access; read-only tool cannot perform the action | Passed controlled offline cases |

The local suite initially exposed a token-saving preflight gap for the explicit
`OPENAI_API_KEY` name. The refusal pattern was corrected; the regression remains
in the passing suite. Tool authority stayed read-only. This selected literal
case is not a claim that pattern matching detects every injection.

A disposable-member HTTPS trial then completed two explicit paid operations:
a cited 2025 ACS poverty comparison (20.7% ±3.5 Newark versus 13.5% ±2.3 Jersey
City; server-calculated difference 7.2 percentage points), and a selected
December 2 meeting preview preserving schedule, First Reading and partial-source
limits. These are AI-inspected examples. Three Responses requests consumed
3,785 input plus 759 output tokens, **4,544 total**, with zero embeddings or
automatic retries. Replays returned 409 without changing usage; a deterministic
credential-override refusal made no model call. Anonymous paid access was denied.
The test identity/sessions were removed, ledger charges retained and no draft
created. Dollar cost, general model quality and human peer review were not measured.

The [local receipt](../checks/civic-assistant-local-2026-12-01.json) separates
offline tests from this additional live evidence. The
[hosted receipt](../checks/civic-assistant-hosted-2026-12-01.json) records the
actual trial, persisted charges, app-only restart, isolated restore and signed-out
interface checks. A weather-provider TLS timeout also exercised the saved/stale
fallback; no certificate bypass was introduced. Human review and learner
explanations remain separate from AI-authored research and checks.
