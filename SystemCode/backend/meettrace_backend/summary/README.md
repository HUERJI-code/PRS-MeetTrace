# C: summary service and source checks

A's unpublished local candidate CLI disables summaries. Explicit injection into generic TurnAdapter requires service version and provenance['summary']; RealAdapter reads identity from service turn_provenance. Both independently validate summary_revision. All coarse segments have needs_review, continuing to trigger this service's owner-null safeguard. See [processing routes, prerequisites and validation limits](../../../../Miscellaneous/A_PROCESSING_ROUTES.md).

`SummaryService(TranscriptResult, summary_revision, Context) -> SummaryResult` is implemented and connected to full HTTP orchestration and summary retry through explicit `--summary-services`. It defaults to disabled, independently of `--model-services`. HTTP summary-only mode can retry existing real transcripts in the database without loading speech models.
The user selected OpenAI `gpt-6-luna` for initial validation; code hardcodes no provider/model defaults.
A limited 105.2-second real sample generated 5 key points, 0 decisions and 0 action items. Human review confirmed complete reference coverage for all key points, but two minor semantic strengthenings of ambiguous transcription remain. This does not establish comprehensive semantic or full-summary quality acceptance. Credentials were injected only through the user's PyCharm runtime environment; the agent never reads or records their values.
Result contract shapes remain unchanged. A integrates HTTP lifecycle, process limits and persistence; see the [backend guide](../../README.md).

## Behavior

- The model generates key points, decisions, action items and context-unit references. Each private output item allows only four required fields, `text/source_segment_ids/owner/due_date`; legacy `evidence/quote` fields are explicitly rejected. The service generates item_id/result versions; the model cannot specify or override meeting/revision.
- Private consecutive context units are built in segment order, then chunked as complete units. Sentence-ending `.?!` (allowing quotes/brackets) or an explicit speaker change forms a boundary. Unknown speakers may continue existing context without establishing identity. Natural boundaries take priority; short pauses do not establish sentence completion.
- Each unit contains at most 24 source segments, targeting at most 2000 characters and 30 seconds of known span (max(end)-min(start)). A valid single source segment exceeding 30 seconds or 2000 characters retains its full text with `context_incomplete`; only the original chunk JSON byte budget applies, without a new rejection based on window targets. Long unpunctuated speech uses advancing sliding windows, overlapping at most 6 tail segments and no more than half the previous window. Drop overlap if it prevents the next large segment fitting, avoiding duplicate-only windows. Windows never cross natural boundaries/explicit speaker changes. Only original byte budgets (reusing safe `summary_segment_too_large`) or chunk-count limits fail before the first request while preserving the transcript.
- Models may cite only this chunk's unit IDs (the first source segment ID), at most 12 units per item and 2000 text characters. Model input hides the source-segment mapping. After checking units exist, belong to the chunk and are unique, the server constructs complete verbatim evidence directly from the transcript and expands every original `source_segment_ids`. Public output retains original transcript IDs without new evidence fields; units are not split across chunks.
- Fallback windows carry `context_incomplete` and adjacent unit IDs in `context_neighbors`; single overlong segments are also incomplete and do not imply sentence completion. Prompts require conclusions dependent on truncated edges to co-cite neighboring units supplying missing conditions; omit conclusions when neighbors are outside the chunk. The server does not claim to detect semantic edge dependency; bounded overlap cannot cover arbitrary long-distance dependencies.
- This structural safeguard prevents selected context units from citing permission/action while dropping conditions, negation or objects within the same unit. It does not indiscriminately attach the entire request chunk. Units may include irrelevant phrases; cross-unit/speaker conditions and factual entailment still require human review.
- Action owner/due_date are null without explicit evidence. Non-null values must occur exactly in at least one cited unit's complete original text.
  Any cited needs_review segment forces owner=null to avoid treating an uncertain speaker as the task owner.
- Public validate_summary finally binds current meeting_id/transcript_revision.
  Source times remain transcript queries; summaries add no invented timing fields.
- Real references and authentic verbatim evidence do not prove semantic support. A fabricated conclusion citing real units can still pass structural/source checks. The service provides no automatic entailment or factual correctness guarantee; human review remains necessary.
- Empty transcripts return empty arrays without calling the model. Failure of any chunk returns no partial summary; existing pipeline logic preserves the transcript and records summary failure.

## Long text and merge

Chunk complete consecutive context units in order, defaulting to at most 12,000 UTF-8 bytes per chunk (unit JSON including original-ID mapping) and 32 chunks.
Speaker JSON is at most 8,000 bytes, with separate fixed overhead for prompts/meeting information.
Byte budgets are not model token counts; adjust for the selected provider's context window.
Oversized segments or excess chunks fail before the first call, without discarding tails or silently truncating text.

After per-chunk generation, deduplicate within each category by identical normalized text and merge source IDs.
Conflicting owner/due values for identical text become null; contradictions with different wording remain separate items.
There is no additional global summarization model call; semantic duplicates with different wording may remain, and cross-chunk context may affect quality.
Later human evaluation should cover cross-chunk decisions, duplicates, conflicts and omissions near the recording end.

Prompt constraints after full-meeting review on 2026-10-28: each item's citations must themselves support whether an event is planned, attempted or completed; uncited later text cannot establish completion. Preserve the scope of individuals/some participants/the whole group and can/may/should/will strength of possibility, recommendation and commitment, even with owner=null.
For ambiguous “we”, use subject-free topic/plan wording rather than group/team/participants/everyone. Prompts contain original generic wording examples, not meeting facts. Nonessential damaged agenda phrases need not be quoted verbatim and marked unclear; preserve readable substantive content.
Optional suggestions remain key points; action items require explicit task commitment/agreement. Prioritize objectives, constraints, substantive proposals, unresolved questions and follow-up, usually 0–3 concise key points per chunk. This is a soft target, never a count-based truncation of important content. Related facts may combine within the 12-unit citation limit; omit low-value chatter, repeated examples and uninterpretable fragments. Preserve exact deduplication and full-unit source expansion without extra model calls or heuristic semantic merging that could conflate different facts. These prompts still need real-summary review; offline tests cannot establish semantic quality.

## Configurable provider

`ChatCompletion` uses an HTTPS Chat Completions-shaped endpoint with messages, model, response_format=json_object and max_completion_tokens. Responses require one choices entry, finish_reason=stop and string message.content; refusals, truncation, unknown fields and invalid summary JSON are rejected.
Basis: [official API reference](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create).
Compatible services must support these fields; not every service claiming compatibility is assumed usable.
There is no default provider URL or model. Current HTTP assembly explicitly uses `SummaryServiceConfig` and `create_app` (below).
Standalone low-level callers may use `build_from_env()`, which reads:

- `MEETTRACE_SUMMARY_ENDPOINT`: complete HTTPS completion endpoint without key/query.
- `MEETTRACE_SUMMARY_MODEL`: a supported model name, preferably a pinnable version.
- `MEETTRACE_SUMMARY_API_KEY`: server environment only, never Git/frontend.
- `MEETTRACE_SUMMARY_REASONING_EFFORT`: optional; absent means the field is not sent and legacy provider identity is retained. Explicit values enter version identity and are not inferred from model names.

Code does not automatically read .env; deployment environments/launchers inject values. Never paste keys into logs or chat.
Version identity derives from model configuration, prompts, structure, chunking policy and budgets, excluding keys.
Provider/model configuration changes alter service.version; mutable provider aliases may still change actual behavior.

Defaults allow at most 2 attempts per chunk, 2,500 output tokens per attempt, with bounded retry for 429, 500, 502, 503, 504 and network transport errors.
400/401/403/redirects are not retried; errors include no keys, response bodies or transcripts.
Requests do not follow redirects or forward credentials elsewhere. Responses are capped at 256,000 bytes.
At most 32*2=64 HTTP attempts are allowed, also bounded by the overall deadline; this is not an actual cost budget.
Retrying timed-out requests may incur duplicate charges; confirm the model, budgets and data transmission scope before real enablement.

The initial OpenAI example uses complete endpoint `https://api.openai.com/v1/chat/completions`, model `gpt-6-luna` and explicit `reasoning_effort=none`. This model supports Chat Completions; see the [official model guide](https://developers.openai.com/api/docs/models/gpt-6-luna) for reasoning values/defaults.
`max_completion_tokens` limits total generation including reasoning, not visible JSON length or actual cost.
Generic configuration accepts official API effort names; providers determine each model's supported subset. Unsupported fields fail explicitly without automatically retrying another configuration.

Context supplies cooperative cancellation/deadlines. HTTP timeouts are at most 15 seconds and bounded by the remaining deadline.
A stop cannot immediately kill blocking network reads; cancellation usually takes effect at checks after a read returns or times out.
Direct ChatCompletion / GroundedSummaryService construction can adjust attempts, output and chunk budgets.

## Explicit HTTP assembly and budgets

`SummaryServiceConfig` is frozen, key-free configuration serializable to workers. It fixes endpoint, model, reasoning and budgets; later environment endpoint/model changes cannot redirect existing tasks. Only API keys are read from the environment when child processes execute the summary stage.
Versions derive from C's provider/prompt/schema/chunking identity and HTTP deadline policy; changing keys does not change versions.
Keys never enter configuration, CLI arguments, database, logs or documentation files; `.env` is not read automatically.

| Environment variable (all prefixed `MEETTRACE_SUMMARY_`) | Default | Range/meaning |
| --- | --- | --- |
| `SERVICES` | `false` | Explicit `true` or `--summary-services` enables |
| `ENDPOINT` / `MODEL` | None | Required when enabled |
| `TIMEOUT_SECONDS` | `120` | Finite positive value, at most 21600 seconds |
| `ATTEMPTS` | `2` | 1–3 per chunk |
| `MAX_COMPLETION_TOKENS` | `2500` | 128–8000 per attempt, including reasoning |
| `CHUNK_BYTES` | `12000` | 512–48000 UTF-8 bytes per chunk |
| `MAX_CHUNKS` | `32` | 1–64; overflow fails before the first call |
| `REASONING_EFFORT` | Not sent | Explicit `none` allowed; never auto-selected |

Configuration `budget_manifest()` reports attempt/output request ceilings, input/response byte limits and deadline.
Defaults allow 64 HTTP attempts and a requested total generation ceiling of 160000 tokens, still bounded by deadlines and input chunks. These are engineering limits, **not a guaranteed cost ceiling**.
The 120 seconds includes waiting for the database-level `summary_calls` gate and request handling; full tasks also obey remaining model-job deadlines.
Full/explicit-retry summary sequences in the same database share the gate without concurrent sending; different databases have no global cost coordination.

Inject `MEETTRACE_SUMMARY_API_KEY` through a trusted server environment or secure session first; never put real keys in these commands/files. Only nonsecret configuration follows:

```powershell
$env:MEETTRACE_SUMMARY_ENDPOINT='https://api.openai.com/v1/chat/completions'
$env:MEETTRACE_SUMMARY_MODEL='gpt-6-luna'
$env:MEETTRACE_SUMMARY_REASONING_EFFORT='none'
$env:MEETTRACE_SUMMARY_ATTEMPTS='1' # Explicit single attempt for initial short-sample validation
.venv/Scripts/python.exe SystemCode/backend/run.py --summary-services
# Add --model-services to also process new uploads.
```

Configuration ready means only that local endpoint/model/key and worker startup requirements are met. It checks neither provider connectivity, account quota nor generation quality; startup sends no network probe.
Full orchestration atomically publishes transcripts before summary calls; missing/invalid keys, timeout, cancellation or bad references never roll transcripts back.
After failure, `POST /api/v1/meetings/{meeting_id}/summary/retry` uses the existing `transcript_revision` body to create a new explicit retry; disabled/not-ready returns 409. Billable calls are not replayed automatically after shutdown/crash; a new explicit request is required.
Completed meetings with a current successful summary reject retry (409 version_conflict); this endpoint serves existing transcripts lacking a current summary.
Restart after prompt/configuration changes to load the new service version. To evaluate a new complete workflow, upload the original audio again as a new meeting, retaining the old meeting/transcript as control. Speech processing reruns without changing the old transcript.

## A/B integration

Existing backend dependencies include pinned httpx/httpcore/certifi; no second backend is added.
For current HTTP use, pass frozen runtime configuration so the app manages independent workers, database call gates and termination/recovery:

```python
from meettrace_backend import create_app
from meettrace_backend.processing.config import ModelServiceConfig
from meettrace_backend.summary.config import SummaryServiceConfig

summaries = SummaryServiceConfig.from_environment(enabled=True)
app = create_app(model_config=ModelServiceConfig.from_environment(enabled=True),
                 summary_config=summaries)
# HTTP summary retry for existing real transcripts without loading speech models:
# app = create_app(model_config=ModelServiceConfig.from_environment(enabled=False),
#                  summary_config=summaries)
```

Do not connect current real HTTP summaries through `create_app(summary_services=...)`. That legacy injection serves standalone/mock thread paths, lacks the independent summary worker and `summary_calls` gate, and cannot mix with explicit real mode above.
`build_from_env()`, direct `ChatCompletion` / `GroundedSummaryService` construction or manual `Services.summary` replacement remain available to standalone tools/low-level internal calls. Callers supply Context/resource limits themselves; this does not provide HTTP process isolation, concurrency gates or crash recovery.
Existing pipeline storage handles summary results/version races; real versions must never mix into `demo=True` / mock services.

## Explicit standalone execution

After setting the environment variables above, this command sends transcripts to the selected service and may incur charges; the example itself is not an execution record.
Input is public TranscriptResult JSON, at most 5 MiB; paths resolve from the current directory.

```bash
python SystemCode/backend/run_summary.py --transcript Dataset/example-transcript.json --summary-revision 1
```

stdout returns public SummaryResult; failure exits 2; overall timeout defaults to 120 seconds.
This entry point only generates results without database writes; production summary revisions must be assigned by the existing pipeline.

## Validation and remaining quality acceptance

```bash
python -m pytest SystemCode/tests/test_summary_service.py -q
```

Tests use original synthetic transcripts and httpx.MockTransport, covering versions, server source mapping, unknown owners, chunk tails, duplicates/conflicts, input budgets, cancellation, HTTP retry, error redaction, truncated responses and missing configuration.
Backend tests provide offline checks for HTTP configuration, independent workers, concurrency gates and transcript preservation after failure.
Real `gpt-6-luna` / reasoning `none` passed multiple short-sample functional checks; full-meeting human quality acceptance remains necessary. The following early limited real-sample record is not a conclusion about every current version. Its version was `summary-http-v1-ab1b434fc300200ee61a8304`. All 5 key points had complete source coverage, with the first and budget items fully supported; two passages still overstated questions/proposals or topic shifts. Damaged/ambiguous transcription should retain uncertainty without supplying missing words or inferring adoption/abandonment. Prompt constraints are not automatic semantic guarantees; actual outputs still need human review.

2026-10-28 citation-context fix: version identity now includes unit boundaries, overlap/budget policy and server-side verbatim evidence protocol. No extra model-validation request type is added. Overlap may change chunk count; all windows retain existing chunk/call/deadline limits. Unit metadata aggregates needs_review/uncertain/overlap; combined units invent no timing and any cited needs_review still forces owner=null. Complete-unit citations cannot guarantee semantic support, especially for cross-unit conditions, decisions/suggestions and contradictions. Human review remains required; automatic factual correctness is not claimed.

Public summary-failure `error.code` remains `summary_failed`. Full and summary-only paths write only fixed allowlisted `SummaryFailure` categories to `error.details.reason`: input budgets, provider refusal/unavailability, oversized/truncated/malformed responses and summary output shape/refs/fields validation failures (historical quote categories remain recognized). Unknown exceptions/arbitrary text never enter reason; raw provider responses, transcripts, credentials and tracebacks are not logged. Diagnostics neither replay billable requests nor explain historical failures lacking a saved reason.

Pydantic shape diagnostics map only fixed error types, exposing no locations, input values or validation body.
