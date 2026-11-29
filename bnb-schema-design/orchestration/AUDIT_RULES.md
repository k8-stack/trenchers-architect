# Rules for every phase 0/1 audit agent (read-only)

- Read `/home/anand/TrenchersAI/architect/bnb-schema-design/PROMPT.md` sections 1, 2, 4 first. Section 2 rules are absolute.
- READ ONLY. No writes to any database, Blob, cluster, VM or git branch. No deletes. No new downloads. No deploys.
- Read code with `git -C /home/anand/TrenchersAI/solana-terminal show origin/<branch>:<path>` and `git ... ls-tree -r origin/<branch>`, `git diff origin/robinhood...origin/BNB`. Never checkout/pull/stash the shared clone.
- Never print secrets, SAS, keys, RPC URLs with keys.
- Test cluster: kubeconfig `~/.kube/hood-testing`, ns `ft-1`, pod `clickhouse-evm-0`. SELECT-only queries.
- Every Markdown file starts with: Purpose, Summary (one line), Status, Owner session, Last updated (2026-11-25), Sources, Open questions, Next actions.
- Style: lead with the answer, short plain sentences, tables, no em dashes, label every number MEASURED or ESTIMATE, cite file:line or the query you ran for every claim.
- List every defect you find in a final section "Defects" as rows: `| ID | Item | Severity (high/med/low) | Evidence |`. Use your prefix for IDs.
- Do not edit files other than the ones your brief names.
