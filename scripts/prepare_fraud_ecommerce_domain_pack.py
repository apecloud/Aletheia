#!/usr/bin/env python3
"""Build the pinned fraud-ecommerce domain pack snapshots from the local CSV."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "domain_packs" / "fraud-ecommerce"
TRANSACTION_IPS = (
    732758368,
    2809315199,
    2621473820,
    1334106171,
    1367517507,
    2011989144,
    3840542443,
)


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transactions", type=Path, default=ROOT / "datasets/fraud-ecommerce/Fraud_Data.csv")
    parser.add_argument("--ip-countries", type=Path, default=ROOT / "datasets/fraud-ecommerce/IpAddress_to_Country.csv")
    args = parser.parse_args()

    transactions = pd.read_csv(args.transactions)
    ranges = pd.read_csv(args.ip_countries)
    transactions["ip_address"] = transactions["ip_address"].astype("int64")
    for column in ("lower_bound_ip_address", "upper_bound_ip_address"):
        ranges[column] = ranges[column].astype("int64")

    records = []
    ip_ranges = {}
    for transaction_id, ip_address in enumerate(TRANSACTION_IPS, start=1):
        matches = ranges[
            (ranges["lower_bound_ip_address"] <= ip_address)
            & (ranges["upper_bound_ip_address"] >= ip_address)
        ]
        if matches.empty:
            range_id = []
            country = None
        else:
            match = matches.iloc[0]
            range_id = 100000 + transaction_id
            country = str(match["country"])
            ip_ranges[str(range_id)] = {
                "range_id": range_id,
                "lower_bound_ip_address": int(match["lower_bound_ip_address"]),
                "upper_bound_ip_address": int(match["upper_bound_ip_address"]),
                "country": country,
            }
        row = transactions.loc[transactions["ip_address"] == ip_address].iloc[0]
        records.append({
            "transaction_id": transaction_id,
            "user_id": int(row["user_id"]),
            "signup_time": str(row["signup_time"]),
            "purchase_time": str(row["purchase_time"]),
            "purchase_value": int(row["purchase_value"]),
            "device_id": str(row["device_id"]),
            "source": str(row["source"]),
            "browser": str(row["browser"]),
            "age": int(row["age"]),
            "ip_address": ip_address,
            "class": int(row["class"]),
            "ip_range_id": range_id,
        })

    field_omitted = [{**record, "ip_address": None, "ip_range_id": None} if record["transaction_id"] == 1
                     else dict(record) for record in records]
    write_json(PACK / "snapshots/captured/records.json", records)
    write_json(PACK / "snapshots/captured/ip_ranges.json", list(ip_ranges.values()))
    write_json(PACK / "snapshots/field_omitted/records.json", field_omitted)
    write_json(PACK / "snapshots/field_omitted/ip_ranges.json", list(ip_ranges.values()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
