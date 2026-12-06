---
title: Option A lever skeleton (phase 1 PR 1)
status: pending review — do not merge until humans accept
related:
  - docs/design/lever-contract-v0.1.md
  - avaleror/rodeo-lever-design docs/13, docs/16, docs/17
  - GitHub issue #345 / PR #346
---

# Option A skeleton (trimmed)

Additive `rodeo.lever` package. Scope matches **docs/16 phase 1 PR 1** after the docs/17 review of the first skeleton.

## Ships now

```bash
rodeo lever plan --stack FILE [--out plan.json]
```

- Package layout + thin `LeverBackend` / `LibvirtDirectBackend` (observe only)
- Import lint: `rodeo.lever` ↛ workshop modules
- Q4: `names_safe_to_clean_lever` uses namespaced `<metadata>` / `lever:id`; labs keep `rodeo:plan=` description rule
- Q7: bridge-only; refuse `default` / `virbr0` / NAT
- Q9: `opaque_user_data` helper (attach, never parse)
- Plan preview JSON validated against frozen plan schema
- Contract v0.1 treated as **draft** until phase 0 / v0.2

## Explicitly deferred (docs/16 D7)

`apply` / `destroy` / `start` / `stop` CLI verbs exist only to print a clear deferral. Real define, inventory emit, and destroy wait for the reconciler (phase 4), not transitional Ansible.

## Why the trim

The first push claimed apply/destroy but: define never ran, inventory invented `readiness: defined` without a domain, Ansible errors were swallowed, destroy would leak volumes, and the lab `rodeo:plan=` marker could collide with a same-named lab. See docs/17 and the PR review on #346.

## Not in this PR

Per-stack NAT, renderer, read-only live plan (phase 1 PR 3), `rodeo up` → lever, MCP tools, Option B, SVMM.
