# Bedrock Production Stack

[![CI](https://github.com/MukundaKatta/bedrock-production-stack/actions/workflows/ci.yml/badge.svg)](https://github.com/MukundaKatta/bedrock-production-stack/actions/workflows/ci.yml)

Three small, MIT-licensed Python libraries for teams running Anthropic Claude on AWS Bedrock in production. Each one solves a different failure mode that the major frameworks leave open. They compose, but each is independently useful.

This repo is the front door. The libraries live next door.

## The three libraries

| Library | Solves | Status |
|---|---|---|
| **[bedrockcache](https://github.com/MukundaKatta/bedrockcache)** | Anthropic prompt caching silently breaks when called through Bedrock + LiteLLM + framework abstractions. Static audit at request time. Six supported backends. | [![pypi](https://img.shields.io/pypi/v/bedrockcache.svg)](https://pypi.org/project/bedrockcache/) |
| **[bedrockstack](https://github.com/MukundaKatta/bedrockstack)** | Bedrock-aware retry policy, thread-safe cost ledger with scope tags, and `AnthropicBedrock` ↔ native Anthropic streaming-error parity. Three primitives every team rewrites. | [![pypi](https://img.shields.io/pypi/v/bedrockstack.svg)](https://pypi.org/project/bedrockstack/) |
| **[ragvitals](https://github.com/MukundaKatta/ragvitals)** | Five-dimensional production drift detection for RAG: query distribution, retrieval relevance, embedding drift, response quality, judge drift. Library not platform. | [![pypi](https://img.shields.io/pypi/v/ragvitals.svg)](https://pypi.org/project/ragvitals/) |

Zero runtime dependencies on any of them. CI green on Python 3.10–3.13.

## Why this stack exists

The HN $37,901 [AWS Bedrock prompt caching incident](https://news.ycombinator.com/item?id=47933355) is one symptom of a wider pattern: the production-grade pieces for Bedrock + Claude don't live in any single library. Teams end up writing the same retry, the same cost ledger, the same prompt-caching audit, the same drift watcher.

`bedrockcache` + `bedrockstack` + `ragvitals` are those primitives, factored out and shipped.

## Install

```bash
pip install bedrockcache bedrockstack ragvitals
```

Or pick the ones you need.

## A 50-line example using all three

```python
import boto3
from bedrockcache import audit, Backend
from bedrockstack import Ledger, RetryPolicy, Usage, bedrock_default
from ragvitals import (
    Detector, ResponseQuality, RetrievalRelevance, Trace,
)

bedrock = boto3.client("bedrock-runtime", region_name="us-east-1")
policy  = bedrock_default()
ledger  = Ledger()
det     = Detector(dimensions=[
    RetrievalRelevance(metric="hit_rate", k=10),
    ResponseQuality(score_keys=["faithfulness", "relevance"]),
])

def rag_call(query: str, user_id: str) -> str:
    # 1. Build the Bedrock Converse request.
    request = build_converse_request(query)

    # 2. Audit prompt caching BEFORE the request goes out.
    report = audit(request, Backend.BEDROCK_CONVERSE)
    if not report.will_cache:
        # In CI this would assert_caches(); in prod, log + page.
        log.warning("cache miss expected: %s", report.errors)

    # 3. Send with Bedrock-aware retries.
    with ledger.scope(user_id=user_id, feature="rag"):
        resp = policy.call(lambda: bedrock.converse(**request))

    # 4. Record cost.
    usage = resp["usage"]
    ledger.record(
        model=request["modelId"],
        usage=Usage(
            input_tokens=usage["inputTokens"],
            output_tokens=usage["outputTokens"],
            cache_read_input_tokens=usage.get("cacheReadInputTokens", 0),
            cache_creation_input_tokens=usage.get("cacheWriteInputTokens", 0),
        ),
    )

    answer = resp["output"]["message"]["content"][0]["text"]

    # 5. Ingest into the drift detector.
    det.ingest(Trace(
        timestamp=now(),
        query=query,
        relevance_labels=[1, 0, 0, 0, 0],
        response=answer,
        judge_scores={"faithfulness": judge_score(query, answer), "relevance": ...},
        metadata={"user_id": user_id},
    ))

    return answer

# At end of day:
print(f"$ this hour: {ledger.dollars(feature='rag'):.2f}")
print(det.report())
det.commit_window()
```

The runnable version is in [`examples/end_to_end.py`](examples/end_to_end.py).

## Comparison to alternatives

| You want | This stack | Phoenix / Langfuse | Helicone | LiteLLM |
|---|---|---|---|---|
| Prompt-caching audit at request time | `bedrockcache` | — | — | partial (cache_control passthrough only) |
| Bedrock-aware retry policy | `bedrockstack` | — | — | yes |
| Per-trace / per-user cost ledger in your own process | `bedrockstack.Ledger` | trace-based, hosted | proxy-based | yes via proxy |
| AnthropicBedrock ↔ native error parity | `bedrockstack.wrap_stream` | — | — | partial |
| 5-dimensional RAG drift detection in your own process | `ragvitals` | most dims, platform | most dims, platform | — |
| Bring your own time-series store | yes | no (vendor backend) | no (vendor backend) | n/a |
| Zero runtime dependencies | yes | no | n/a | no |

The honest framing: Phoenix, Langfuse, and Helicone are platforms. The Bedrock Production Stack is a set of libraries. Different form factor, different tradeoffs. If you want hosted dashboards, the platforms are better. If you want a library you can `import` into a Lambda or pin in a `requirements.txt`, this is the stack.

## Articles

A weekend's worth of practitioner posts on these libraries:

- [Your RAG works on Claude. Does it work on Gemma 4?](https://dev.to/mukundakatta/your-rag-works-on-claude-does-it-work-on-gemma-4-drift-detection-across-model-families-3035) — using ragvitals to catch the drift dimension that fires when you swap generators.
- [Hardening a Notion MCP workflow with seven small utility MCP servers](https://dev.to/mukundakatta/hardening-a-notion-mcp-workflow-with-seven-small-utility-mcp-servers-1eho)
- [Agents that monitor themselves on Tiger's Agentic Postgres](https://dev.to/mukundakatta/agents-that-monitor-themselves-a-self-auditing-rag-on-tigers-agentic-postgres-3661) — exposing ragvitals' dimensions as SQL functions for self-audit loops.
- [Hardening Algolia MCP Server](https://dev.to/mukundakatta/hardening-algolia-mcp-server-the-same-way-i-hardened-notion-mcp-seven-small-filters-8fo)
- [A 60-line Redis sink for ragvitals](https://dev.to/mukundakatta/a-60-line-redis-sink-for-ragvitals-production-drift-in-the-same-redis-you-already-run-2p35)
- [What I shipped in a weekend](https://dev.to/mukundakatta/what-i-shipped-in-a-weekend-3-python-libraries-6-articles-a-homebrew-formula-and-an-upstream-pr-fa7) — retrospective with the build log.

## Install channels

```bash
# pip (canonical)
pip install bedrockcache bedrockstack ragvitals

# Homebrew (bedrockcache CLI only)
brew install MukundaKatta/tap/bedrockcache

# Docker (bedrockcache CLI only, multi-arch)
docker pull ghcr.io/mukundakatta/bedrockcache:latest
```

## License

MIT. Each library has its own LICENSE; this repo is also MIT.

## Related work by the same author

A separate JavaScript-flavored production stack lives at [agent-stack](https://github.com/MukundaKatta/agent-stack) — the @mukundakatta/agent* libraries on npm (fit, guard, snap, vet, cast). Different language, same philosophy: small libraries, BYO LLM, zero deps.
