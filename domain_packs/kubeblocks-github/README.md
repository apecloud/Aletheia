# KubeBlocks GitHub domain pack

This directory is a declarative Domain Pack. `pack.json` owns the tenant mapping, graph schema, pinned snapshot sets, action declarations, competency questions, and runtime adapter names. `python -m aletheia.domain_pack validate kubeblocks-github` checks that these references and business cases are internally consistent before replay or review.

`competency_questions.json` freezes the business question, action name, subject, scope and expected answer for each case. The answer includes the relation predicate, traversal direction, typed graph neighbor IDs, matched evidence, per-condition results and aggregate verdict. `direction: lacks` describes the predicate. `edge_orientation: incoming` or `outgoing` describes traversal from `subject_type`; `target_type` is the graph edge's range type, even for an inverse action query.

| Scope | Input and interpretation |
| --- | --- |
| `captured` | Selected fields from five real PRs and five issues in the local `apecloud/kubeblocks` export. The user list contains referenced reviewers and assignees. The commit list is empty. An inverse query scans these five PRs. The full application snapshot can have additional neighbors. |
| `field_omitted` | A deliberate fault injection derived from PR #10819 and issue #10796. The PR's `closes_issue_numbers` field was removed. Its one-record inverse scan exercises incomplete extraction. |

PR #10822 names #10816 in its captured body. The inverse case expects #10818, #10820 and #10822, with evidence from each PR. In the captured fixture, PR #10819 has a readable empty list. In the fault-injection fixture the same PR has no such field. Both fixtures lack complete historical coverage, and the reviewer list has no request timestamps.

Run `python -m evals.github_action_replay --json` for the per-case report, or `python -m unittest tests.test_github_action_replay` to also run the mutation checks. The replay reads the pack, invokes the importer's in-memory graph builder and the review API's snapshot evaluator, and requires no database, GitHub credentials or model service.

To open the same fixture in the existing review UI, start the API server in a configured Aletheia environment with an approved KubeBlocks `CLOSES` link definition:

```bash
python -m aletheia.interfaces.api.server --host 127.0.0.1 --port 8784 --disable-continuous-enrichment-scheduler --github-snapshot-dir domain_packs/kubeblocks-github/snapshots/captured
```

Use tenant `kubeblocks-github-v1`, action `RequestIssueLinkForOrphanedPullRequest`, and PR #10822. The unified read-only trial endpoint is `/api/domain-packs/kubeblocks-github/actions/RequestIssueLinkForOrphanedPullRequest/trial?type=PullRequest&number=10822`. Follow the evidence to issue #10816 and inspect its incoming PRs with `FlagUndocumentedIssueClosure`. For the incomplete-field demonstration, select PR #10819 and pass `snapshot=field_omitted`; the API checks the tenant, approved link signature, pack schema and action direction before reading the selected snapshot.

## Compare a candidate condition

Open a supported GitHub action and expand **Replay a candidate condition against the fixed baseline**. The comparison uses the committed competency fixtures and the repository action template, irrespective of which snapshot is selected for object browsing. The form is initialized from the stored condition when available. For older versions it starts with a hypothetical presence check. Running it leaves the action and the snapshot untouched.

Running a candidate also updates the page permalink with the candidate condition. Opening that permalink reloads the form and automatically replays the same candidate, so reviewers can share the exact comparison without exporting browser state.

The same comparison runs offline:

```bash
python -m evals.github_action_replay --candidate domain_packs/kubeblocks-github/proposals/require_closing_issue.json --json
```

The report counts verdicts that changed, stayed the same, or could not be evaluated for the selected action. It also counts baseline questions about other actions. Inspect a case for the scope, verdicts, deciding checks and exact evidence. Proposed changes between `has` and `lacks` reuse the same graph and evaluator. A different relation or endpoint is reported against each affected question until there is a validated evaluator for that change. The CLI returns zero for a valid comparison, including expected verdict changes, and nonzero for a blocked comparison, baseline regression or invalid proposal.

## Preview an ontology schema change

Relation changes use the same pinned questions and evidence as condition changes:

```bash
python -m evals.github_action_replay --schema-candidate domain_packs/kubeblocks-github/proposals/rename_closes_to_resolves.json
python -m evals.github_action_replay --schema-candidate domain_packs/kubeblocks-github/proposals/change_closes_signature.json
```

A rename with the same `PullRequest → Issue` signature reruns only the seven affected PR-side and Issue-side cases and shows that verdicts, graph neighbors, evidence and checked-record scope remain unchanged. A signature change is blocked case by case unless a validated evaluator covers the new endpoints. The read-only API equivalent is `/api/ontology/github-schema-impact?relation=CLOSES&candidate_name=RESOLVES&domain=PullRequest&range=Issue`; the route is tenant-scoped and cannot read another tenant's replay.

In the review UI, open one of the structured actions and expand **Replay a candidate relation schema change**. The form initializes a same-signature rename, keeps the comparison in shareable URL parameters, shows each affected case with baseline and candidate evidence, and exports the complete JSON report.

Every schema-impact case has a stable review revision, including cases blocked by an unsupported signature. Reviewers can confirm or overturn the three-state verdict, assign a next step, save the reason in browser-local review storage, export selected reviews, and compare multiple exported files. The comparison reports verdict and follow-up disagreements while rejecting exports from another tenant, relation or edge signature.

For a case with a candidate verdict, choose **Confirm candidate verdict** or **Overturn candidate verdict**, enter a reason and save. An overturned verdict also requires a different three-state result. The browser stores feedback for that tenant, action and edition of the case. Changes to the candidate, question, verdict or replay evidence require a fresh review. **Export feedback (JSON)** downloads the saved cases for the current comparison with both sets of evidence and the reviewer’s reasons. Clearing this site's browser data removes local feedback.

Use **Next step** to mark a reviewed case for evidence collection, a rule change, or no follow-up. Older reviews and cases saved without a next step appear under **To triage**. The filter shows counts for this comparison and lets you export just the matching saved reviews with their reasons and evidence. Select **All cases** to see the unreviewed cases again.

To compare feedback from several browsers, run the same candidate, open **Compare review exports**, and select the JSON exports together. Each matching case shows the source files and reasons, with separate indicators for different verdicts and different explicit next steps. Matching copies of one saved review share a single entry. The comparison reads files in browser memory and leaves saved reviews intact. Its JSON download includes the current replay evidence, reviews, source filenames and any skipped records.
