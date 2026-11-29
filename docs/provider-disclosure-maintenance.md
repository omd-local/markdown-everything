# Hosted AI disclosure maintenance

OMD must have a current, verified description of provider data handling before
preparing or executing a Hosted AI request. An unavailable disclosure blocks the
request before loading credentials, validating a model, or calling the provider.
It does not authorize sending Vault evidence to investigate the failure.

## Official policy reviews

Each provider owns its `reviewed_on` value in `omd/provider_disclosure.py`.
OpenAI and Anthropic were reviewed independently on **2026-11-02**. DeepSeek
was reviewed again on **2026-11-18** after endpoint-specific API caching
documentation supplied the missing handling detail.

| Provider | Result | Official source and supported claims |
| --- | --- | --- |
| OpenAI | `ready` | [API data controls](https://developers.openai.com/api/docs/guides/your-data): API content is not used for training by default unless the customer opts in. Abuse-monitoring logs may contain inputs and outputs and are normally retained for up to 30 days, with legal or safety exceptions. Responses application-state storage, prompt caching, and other model or feature policies have separate rules. |
| Anthropic | `ready` | [Organization data retention](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data): standard commercial API inputs and outputs are deleted within 30 days, subject to agreement, feature, policy-enforcement, and legal exceptions. Flagged content and feedback can have longer retention. |
| DeepSeek | `ready` | [API context caching](https://api-docs.deepseek.com/guides/kv_cache/): the API automatically persists input and output prefixes in a per-user disk cache; unused cache usually clears within hours to days. The reviewed [Open Platform terms](https://cdn.deepseek.com/policies/en-US/deepseek-open-platform-terms-of-service.html) do not publish a complete API input/output retention or storage-location rule for evidence sent by downstream applications. The API documentation does not describe an OMD cache opt-out, so OMD does not claim zero retention. |

The following supplementary official sources were reviewed on the applicable
provider date above:

- Anthropic's [commercial model-training policy](https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training)
  supports the no-training-by-default statement, with feedback and explicit
  permission exceptions.
- Anthropic's [covered-model retention policy](https://privacy.claude.com/en/articles/15425996-data-retention-practices-for-covered-models)
  describes mandatory safety retention for selected models, including exceptions
  to some zero-data-retention arrangements. Its [API retention documentation](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)
  describes endpoint and feature distinctions, including schema caching.
- DeepSeek's [cache announcement](https://api-docs.deepseek.com/news/news0802/#security-concerns)
  states that caches are isolated per user; it does not define an API-key
  or account boundary. This concerns the cache, not all provider records.
- DeepSeek's [Open Platform terms](https://cdn.deepseek.com/policies/en-US/deepseek-open-platform-terms-of-service.html)
  describe downstream developer responsibilities and scope limitations. The
  endpoint-specific context-caching documentation is the basis for the API cache
  statement. The general privacy policy was also reviewed, but it explicitly
  excludes downstream developer-application end-user processing rules and is
  therefore not used to claim an API retention period or storage location.

OMD's OpenAI adapter uses `/v1/responses` with `store=false`. This setting is not
a promise of zero retention: abuse-monitoring logs, prompt caches, and applicable
model or feature policies remain relevant. `storage_disabled` records this
adapter setting only. OMD does not configure a provider-approved zero-data-retention
agreement. The Anthropic adapter uses `/v1/messages`; its structured-output schema
does not establish zero retention either.

The DeepSeek adapter uses `/chat/completions`. The reviewed API documentation
does not describe an OMD cache opt-out, so the disclosure states the automatic
cache behavior and the remaining uncertainty about complete API retention and
storage location before consent. `verified=True` means these conservative
statements were verified against current official sources; it is not a claim of
zero retention or a provider-approved zero-data-retention agreement.

## Freshness and renewal

The default lifetime remains 90 days, inclusive. A verified disclosure is usable
on `reviewed_on` through `reviewed_on + 90 days`. Future-dated reviews, missing
records, empty policy metadata, unverified records, and older reviews fail
closed. Unknown providers also fail closed.

For OpenAI and Anthropic, **2027-01-31** is the last usable day and
**2027-02-01** is the first expired day. Their maintenance gate starts failing
on **2027-01-17**. For DeepSeek, **2027-02-16** is the last usable day,
**2027-02-17** is the first expired day, and its maintenance gate starts failing
on **2027-02-02**. A review of one provider never renews another.

To renew a provider:

1. Read its current official policy pages and the rules for the endpoint and
   features the adapter actually uses. Do not rely on search snippets or
   third-party summaries.
2. Record the official URLs, review date, supported claims, and unresolved
   limitations here. Update only that provider's summary and `reviewed_on`.
3. Set `verified=True` only when the applicable statements can be established.
   Otherwise preserve `verified=False` and document the missing evidence.
4. Run boundary, error-sanitization, capability-contract, and maintenance tests,
   followed by the repository checks. Use synthetic source text and injected
   dates; a live Hosted AI request is not required for policy verification.

Never automatically advance `reviewed_on`, extend the 90-day window to bypass
failure, or treat a fresh date alone as verification.

## Maintenance gate

Run the dependency-free check locally:

```sh
make check-disclosures
python -m omd.provider_disclosure --as-of 2026-11-02
python -m omd.provider_disclosure --as-of 2026-11-18
python -m omd.provider_disclosure --as-of 2027-01-17
python -m omd.provider_disclosure --as-of 2027-02-02
```

Without `--as-of`, the check uses the machine's current date. The flag supports
offline simulations and regression tests; it does not renew a disclosure.
`--warn-within-days` defaults to 14. JSON goes to stdout, warnings and failures to
stderr. Exit status is 1 when a review is missing, future-dated, expired, or due
within the warning interval; otherwise it is 0.

A recently reviewed, deliberately unverified provider emits a warning but does
not by itself fail this maintenance check. It still blocks all Hosted AI
requests and becomes review-due on the same schedule. No current provider is in
that state; the rule remains part of the fail-closed maintenance contract.

`make release-tag` depends on this check. The CI disclosure job also runs on
push/PR events, manual dispatch, and a weekly Monday 09:00 UTC schedule. Scheduled
runs execute this lightweight job without running the other test/build jobs.
GitHub's schedule becomes operational only after the workflow is present on the
default branch and Actions is enabled. Monitor failed workflow notifications;
the schedule is an early warning, not a substitute for runtime fail-closed checks.

## Stable error metadata

The public exception types remain compatible:

- `prepare_text_task()` raises `ProviderDisclosureUnavailableError`.
- `execute_text_task()` translates the same condition to `AIServiceError` before
  accessing credentials, the model validator, or the provider requester.

Both expose `provider`, `code`, and `to_dict()`. For example:

```json
{"provider": "openai", "code": "disclosure_unavailable"}
```

The disclosure exception uses `provider: null` for unknown provider inputs.
Adapters should serialize `to_dict()` for machine error metadata. Do not
serialize exception messages, arguments, causes, or arbitrary attributes:
those are not the safe payload contract and may contain private data in other
error paths. The safe disclosure payload contains no API key, source text,
Vault evidence, or HTTP response body. Existing consent, cancellation, and task
validation failures can still take precedence when those preconditions fail.

## Capabilities contract

Protocol v1 permits additive fields. `omd capabilities --json` now includes
`hosted_ai_disclosure` with its own `schema_version: 1`, `checked_on`,
`max_age_days: 90`, and a `providers` object keyed by `openai`, `anthropic`, and
`deepseek`. Each provider record has exactly:

```json
{
  "status": "ready",
  "code": null,
  "reason": null,
  "reviewed_on": "2026-11-02",
  "expires_on": "2027-01-31",
  "policy_url": "https://developers.openai.com/api/docs/guides/your-data"
}
```

Unavailable records use `status: "unavailable"` and
`code: "disclosure_unavailable"`. Reasons are `missing`, `not_yet_reviewed`,
`expired`, or `unverified`; dates and URL are null when the record is absent.
This block is computed locally without evidence, credentials, model validation,
or provider network access. Readiness is neither consent nor proof of model
availability. The service checks disclosure again at preparation and execution,
so an earlier capability result cannot authorize a later expired request.

## Versioning and client follow-up

The public candidate is `0.3.0b6`, a distinct version from the published
`0.3.0b5` whose DeepSeek disclosure remains blocked. The original tested
provider adapter already shipped in b5; this candidate carries the later
2026-11-18 disclosure and its boundary regressions. Do not replace b5 assets
under the same version. Protocol v1 remains unchanged because capabilities and
safe error metadata are compatible. The wheel embeds its build commit in
`omd/_build_info.py`; the PR artifact records both the PR head and tested merge
commit. Publishing a release and updating Homebrew remain separate steps.

OMD Home clients must query disclosure readiness
before collecting Vault evidence, stop immediately with zero evidence when
unavailable, and handle `disclosure_unavailable` from both preparation and
execution. Show a clear **"Nothing was sent"** error with the provider and policy
review context instead of the generic bridge-failed message. Do not fall back to
another provider or retry by sending evidence. An absent or unsupported
readiness contract needs a safe compatibility path, not an assumption of
readiness.
