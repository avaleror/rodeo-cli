---
title: Option A lever skeleton (collaborator note)
status: pending review and test — do not merge until humans have reviewed and tested
related:
  - docs/design/lever-contract-v0.1.md
  - GitHub issue #345
---

# Option A skeleton

Additive package `rodeo.lever` plus CLI group `rodeo lever`.

## Commands

```bash
rodeo lever plan    --stack FILE [--out plan.json]
rodeo lever apply   --stack FILE [--inventory inventory.json]
rodeo lever destroy --stack FILE [-y]
rodeo lever start   --stack FILE --vm NAME
rodeo lever stop    --stack FILE --vm NAME
```

Stack / plan / inventory validate against `rodeo/data/schema/*.schema.json` (v0.1).

## Rules baked in

| Lock | Behaviour |
|---|---|
| Q4 | Lever destroy refuses unmarked domains. Labs keep `names_safe_to_clean`. |
| Q5 | start/stop only (no edit verbs). |
| Q7 | Bridge-only; refuse `default` / `virbr0` / NAT rewrite. |
| Q9 | `opaque_user_data` is attached, never parsed. |
| P6–P8 | Backend protocol is durable. Ansible task files are transitional only. |

## Boundary

`rodeo.lever` must not import workshop modules (enforced by `tests/test_lever_import_lint.py`).
`rodeo up` is unchanged in this PR (no call into `lever.apply` yet).

## Not in this PR

Per-stack NAT template, SVMM, Option B, Operations 1a, MCP lever tools, full Ansible removal, moving workshop phases onto `lever.apply`.
