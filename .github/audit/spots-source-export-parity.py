"""Measure the contract against this checkout. Exit 0 = met, 1 = finding, 2 = unverified."""
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


def observe():
    import csv
    from collections import Counter
    with (ROOT / 'spots.csv').open(encoding='utf-8-sig', newline='') as stream:
        source = Counter((r['name'], r['area']) for r in csv.DictReader(stream))
    rows = json.loads((ROOT / 'spots.json').read_text())
    export = Counter((r['name'], r['area']) for r in rows)
    return [bool(source), sum((source - export).values()), sum((export - source).values())]


def main():
    expected = [True, 0, 0]
    run = "/".join(filter(None, (os.getenv("GITHUB_SHA"), os.getenv("GITHUB_RUN_ID"), os.getenv("GITHUB_RUN_ATTEMPT")))) or "local"
    record = {"rule": 'spots.source-export-parity', "run": run, "expected": expected, "replay": 'python3 .github/audit/spots-source-export-parity.py'}
    try:
        actual = observe()
        evidence = json.dumps(actual, sort_keys=True, allow_nan=False)
        passed = evidence == json.dumps(expected, sort_keys=True, allow_nan=False)
        record.update(actual=actual, status="met" if passed else "finding",
                      sha256=hashlib.sha256(evidence.encode()).hexdigest())
        code = 0 if passed else 1
    except Exception as error:
        record.update(status="unverified", reason=type(error).__name__)
        code = 2
    print(json.dumps(record, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
