#!/usr/bin/env python3
"""Register the actions declared by the KubeBlocks GitHub domain pack."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "scripts"))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from aletheia.core.tenant_registry import default_metadata_db_url  # noqa: E402
from aletheia.domain_pack import load_domain_pack  # noqa: E402
from aletheia.ontology.registry import propose_action  # noqa: E402
from aletheia.ontology.store import ensure_artifact_schema  # noqa: E402

DOMAIN_PACK = load_domain_pack("kubeblocks-github")
DEFAULT_TENANT_ID = DOMAIN_PACK.tenant_id
ACTIONS = DOMAIN_PACK.actions
EVIDENCE_REF = "kubeblocks_github_reasoning_scenarios"


def register_actions(session, tenant_id: str) -> None:
    for action in ACTIONS:
        propose_action(
            session,
            tenant_id=tenant_id,
            name=action["name"],
            description=action["description"],
            applies_to=action["applies_to"],
            trigger_event=action["trigger_event"],
            trigger_condition=action.get("trigger_condition"),
            preconditions=action.get("preconditions", []),
            input_parameters=action["input_parameters"],
            expected_effects=action["expected_effects"],
            guardrails=action["guardrails"],
            confidence=1.0,
            evidence=[EVIDENCE_REF],
            status="approved",
        )
    session.commit()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    args = parser.parse_args()

    metadata_db_url = default_metadata_db_url()
    engine = create_engine(metadata_db_url)
    ensure_artifact_schema(engine)
    session = sessionmaker(bind=engine)()

    print(f"Registering {len(ACTIONS)} actions for tenant {args.tenant_id!r} ...")
    register_actions(session, args.tenant_id)
    for action in ACTIONS:
        print(f"  {action['name']}: applies_to={action['applies_to']}")

    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
