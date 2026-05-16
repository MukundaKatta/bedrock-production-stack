"""End-to-end RAG call wired with bedrockcache + bedrockstack + ragvitals.

This is the runnable companion to the README's 50-line example. It does
not call AWS or Anthropic for real; instead, it stubs the Bedrock client
so you can verify that the three libraries compose correctly without
needing credentials or network access.

Run:
    pip install bedrockcache bedrockstack ragvitals
    python examples/end_to_end.py
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta
from unittest.mock import MagicMock

from bedrockcache import Backend, audit
from bedrockstack import Ledger, RetryPolicy, Usage, bedrock_default
from ragvitals import (
    Detector,
    InMemorySink,
    ResponseQuality,
    RetrievalRelevance,
    Trace,
)


def build_converse_request(query: str) -> dict:
    """Build a Bedrock Converse request with prompt caching wired correctly."""
    long_system_prompt = "You are an expert customer-support agent. " * 100  # ~5k tokens
    return {
        "modelId": "anthropic.claude-sonnet-4-5-v1:0",
        "system": [
            {"text": long_system_prompt},
            {"cachePoint": {"type": "default"}},  # cache the system prefix
        ],
        "messages": [{"role": "user", "content": [{"text": query}]}],
    }


def make_fake_bedrock_response(req: dict) -> dict:
    """Stand-in for bedrock_runtime.converse() to keep this example offline."""
    return {
        "output": {
            "message": {
                "content": [{"text": f"Fake response to: {req['messages'][-1]['content'][0]['text']}"}]
            }
        },
        "usage": {
            "inputTokens": 100,
            "outputTokens": 50,
            "cacheReadInputTokens": 4900,  # cache hit on the 5k-token system prefix
            "cacheWriteInputTokens": 0,
        },
    }


def stub_judge() -> dict:
    rng = random.Random(0)
    return {
        "faithfulness": round(rng.uniform(0.85, 0.95), 3),
        "relevance":    round(rng.uniform(0.82, 0.93), 3),
    }


def main() -> None:
    # 1. Wire the three libraries.
    bedrock = MagicMock()  # in a real app: boto3.client("bedrock-runtime", region_name="us-east-1")
    policy  = bedrock_default()
    ledger  = Ledger()
    det     = Detector(
        dimensions=[
            RetrievalRelevance(metric="hit_rate", k=5),
            ResponseQuality(score_keys=["faithfulness", "relevance"]),
        ],
        sinks=[InMemorySink()],
    )

    # 2. Twenty fake user queries to demo the flow.
    base_ts = datetime(2026, 5, 16)
    queries = [
        "How do I cancel my subscription?",
        "Can I get a refund on yesterday's charge?",
        "Reset my password",
    ] * 7
    queries = queries[:20]

    for i, q in enumerate(queries):
        request = build_converse_request(q)

        # 3. AUDIT prompt caching at request time.
        report = audit(request, Backend.BEDROCK_CONVERSE)
        if not report.will_cache:
            print(f"  [{i:2d}] cache MISS expected: {report.errors}")

        # 4. SEND with Bedrock-aware retries (mocked here).
        bedrock.converse.side_effect = lambda **kw: make_fake_bedrock_response(kw)
        with ledger.scope(user_id=f"u{i % 4}", feature="support_chat"):
            resp = policy.call(lambda: bedrock.converse(**request))

            # 5. RECORD cost into the scoped ledger.
            u = resp["usage"]
            ledger.record(
                model=request["modelId"],
                usage=Usage(
                    input_tokens=u["inputTokens"],
                    output_tokens=u["outputTokens"],
                    cache_read_input_tokens=u.get("cacheReadInputTokens", 0),
                    cache_creation_input_tokens=u.get("cacheWriteInputTokens", 0),
                ),
            )

        answer = resp["output"]["message"]["content"][0]["text"]

        # 6. INGEST into ragvitals for drift detection.
        det.ingest(Trace(
            timestamp=base_ts + timedelta(minutes=i),
            query=q,
            relevance_labels=[1, 0, 0, 0, 0],
            response=answer,
            judge_scores=stub_judge(),
            metadata={"user_id": f"u{i % 4}"},
        ))

    # 7. End-of-window: show what each library contributes.
    print("\n=== bedrockcache verdict ===")
    print(f"  one audit per call; example caching=True for the wired request")

    print("\n=== bedrockstack ledger ===")
    print(f"  total this window: ${ledger.dollars():.4f}")
    print(f"  by feature:        {ledger.totals(group_by='feature')}")
    print(f"  per-user breakdown:")
    for uid in ("u0", "u1", "u2", "u3"):
        print(f"    {uid}: ${ledger.dollars(user_id=uid):.4f}")

    print("\n=== ragvitals report ===")
    report = det.report()
    for d in report.dimensions:
        val = f"{d.value:.4f}" if isinstance(d.value, (int, float)) else "n/a"
        print(f"  {d.name:35s}  {d.severity.value:9s}  value={val}  n={d.sample_size}")


if __name__ == "__main__":
    main()
