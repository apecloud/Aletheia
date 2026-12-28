"""Replay ecommerce fraud competency questions against pinned table snapshots."""

import argparse
import json

from aletheia.domain_pack import load_domain_pack
from aletheia.ontology.table_snapshot import action_trial


DOMAIN_PACK = load_domain_pack("fraud-ecommerce")
CASES = DOMAIN_PACK.competency_questions


def observe(case):
    try:
        actual = action_trial(
            DOMAIN_PACK,
            case["action"],
            subject_type=case["subject_type"],
            number=case["number"],
            snapshot_set=case["snapshot"],
        )["result"]
        differences = {key: {"expected": value, "actual": actual.get(key)}
                       for key, value in case["expected"].items() if actual.get(key) != value}
    except (ValueError, OSError, LookupError) as exc:
        actual = None
        differences = {"evaluation": {"expected": case["expected"], "error": str(exc)}}
    return {**case, "actual": actual, "differences": differences}


def replay():
    return [observe(case) for case in CASES]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    results = replay()
    passed = sum(not result["differences"] for result in results)
    if args.json:
        print(json.dumps({"passed": passed, "total": len(results), "cases": results},
                         indent=2, ensure_ascii=False))
    else:
        for result in results:
            status = "FAIL" if result["differences"] else "PASS"
            print(f"{status}  {result['id']} [{result['snapshot']}]  {result['question']}")
            for field, difference in result["differences"].items():
                print(f"  {field}: {json.dumps(difference, ensure_ascii=False)}")
        print(f"{passed}/{len(results)} passed")
    return int(passed != len(results))


if __name__ == "__main__":
    raise SystemExit(main())
