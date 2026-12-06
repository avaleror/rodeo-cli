---
title: Lever JSON contract v0.1 (draft)
status: draft — not a freeze gate; cut v0.2 after docs/13 phase 0 (docs/17 C2)
related:
  - deep platform audit (store docs)
  - avaleror/rodeo-lever-design decisions 1–6, P1–P9, docs/13, docs/16, docs/17
---

# Lever contract v0.1 (draft)

Language-neutral spine for Option A (`rodeo.lever` inside rodeo-cli), agents, Builder, and a later Go port / optional SVMM backend.

**Draft:** schemas under `rodeo/data/schema/` are useful sketches. They lack docs/13 `id`, typed NICs/disks, host section, and 40-bit MACs. Do not treat v0.1 as frozen for apply.

## Schemas

| File | Role |
|---|---|
| `rodeo/data/schema/stack.schema.json` | Desired infra (bridge-only; optional `id`) |
| `rodeo/data/schema/plan.schema.json` | Diff / actions preview |
| `rodeo/data/schema/inventory.schema.json` | Infra-only emit after honest observe |

Every document carries `"$schema"` and `"v": "0.1"`.

## Verbs

Library + CLI JSON. No lever HTTP daemon.

| Verb | Phase 1 status |
|---|---|
| `plan` | shipped (preview; may list deferred actions) |
| `apply` `destroy` `start` `stop` | deferred to docs/16 D7 / phase 4 reconciler |
| `eject` `open_ports` | later |

## Rules (locked for A)

1. **Ansible is transitional for host prep only.** VM define/diff is Python + libvirt (P6–P8), not role-shaped apply.
2. **Destroy success = observed gone** (domain + volumes), not API ack alone.
3. **Lever destroy refuses unmarked** domains; ownership is `<metadata>` / `lever:id`, not lab `rodeo:plan=` (Q4).
4. **Bridge-only** until a per-stack NAT template exists. Shared `default`/`virbr0` NAT is refused (Q7).
5. **Inventory is infra-only** and **observed**. Never invent `readiness: defined` for a missing domain.
6. **Identity:** persisted random stack `id`; UUID/MAC from docs/13 (not name-based uuid5 alone).
7. **SVMM / Option B / Go rewrite** are out of A scope.
8. **Opaque user-data** crosses unchanged (Q9).

## Event envelope (JSONL)

```json
{"v":"0.1","ts":"2026-12-06T12:00:00Z","step":"vms","status":"started","detail":""}
```

Optional `op` once Operations 1a lands. Exit codes: `0` ok, `1` failed, `75` busy/conflict, `130` cancelled.

## Readiness

`defined` → `powered_on` → `ssh_ok`, only from live observation. Workshop product readiness stays outside lever.
