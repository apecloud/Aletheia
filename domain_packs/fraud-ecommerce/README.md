# Fraud ecommerce pack

This pack proves that `DomainPack` is not GitHub-specific. It uses seven real
transactions and six real IP-to-country ranges from the local Kaggle ecommerce
fraud dataset; source CSV files remain outside the repository.

The evaluator relation is `FROM_IP_RANGE` (`Transaction -> IpRange`).

- Transaction `1` and range `100001` verify outgoing and incoming lookup on the
  same edge.
- Transaction `7` has no covering range in the captured snapshot. Its action is
  `met`, while history remains `unknown`.
- The `field_omitted` snapshot removes transaction `1`'s IP fields. It must
  return `unknown`, not infer absence.

Rebuild the pinned snapshots only when the local source files are present:

```bash
python scripts/prepare_fraud_ecommerce_domain_pack.py
python -m evals.fraud_action_replay
```

Impact replay is read-only. Rename `FROM_IP_RANGE` or change its action
direction through the ontology page to see per-case verdict changes before
approval. Reviewers can confirm or overturn each candidate with a reason and
reviewer identity; decisions are persisted in tenant metadata storage, can be
exported, and compared across reviewers for verdict or follow-up
disagreements. A candidate endpoint signature without a matching runtime field
mapping is blocked case-by-case.
