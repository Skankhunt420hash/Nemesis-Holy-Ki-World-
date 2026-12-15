"""Run the reproducible model benchmark (suite nb-1) against a configured provider.

Usage: python scripts/run_benchmark.py <provider-name> [model]
Every number printed comes from real calls to that provider; nothing is estimated.
"""

from __future__ import annotations

import json
import sys

from sqlalchemy import select

from nemesis.brain import benchmark
from nemesis.core.database import session_scope
from nemesis.domain.enums import UserRole
from nemesis.domain.models import AIProvider, User


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    with session_scope() as s:
        provider = s.scalar(select(AIProvider).where(AIProvider.name == sys.argv[1]))
        owner = s.scalar(select(User).where(User.role == UserRole.OWNER.value).limit(1))
        if provider is None or owner is None:
            print("provider or owner user not found")
            return 1
        model = sys.argv[2] if len(sys.argv) > 2 else provider.default_model
        run = benchmark.start(s, provider, model, actor_user_id=owner.id)
        run_id = run.id
    metrics = benchmark.execute(run_id)
    with session_scope() as s:
        from nemesis.domain.models import ModelBenchmarkRun

        r = s.get(ModelBenchmarkRun, run_id)
        print(json.dumps({"run_id": str(run_id), "model": r.model, "metrics": metrics, "results": r.results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
