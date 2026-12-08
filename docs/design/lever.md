# lever

lever is the infra-only provisioning core inside rodeo-cli: stacks of VMs, networks and disks on
one KVM host, described in a file and checked against libvirt. The model is rodeo-lever-design
docs/13, the plan is docs/16. Nothing here is called by `rodeo up`, `rodeo destroy` or any other
command yet.

## Phase 1 PR 1: contract v0.2, stack loader, ownership mark

### What ships

- Three JSON Schemas under `rodeo/data/schema/`, all `"v": "0.2"`, `$id`
  `https://lever.example/schema/<kind>/0.2` (placeholder until the product has a name, Q10).
  Every object refuses unknown keys.
  - `stack.schema.json`: required random `id` (UUID, no fallback to the name), `name`
    (lowercase, max 32 chars), `owner`, `host`. Networks are typed by `kind`: `nat` with a
    required `cidr` and an optional `pxe` block, `bridge` with a host bridge, `vlan` with a parent
    and a tag 1 to 4094. VMs carry memory, vCPUs, `firmware` (`bios` or `efi`), `autostart`,
    disks (size, optional image), an optional CD-ROM, named NICs, an opaque `user_data` path,
    and the `uuid`, `domain` and per-NIC `mac` overrides. Images need both `url` and `sha256`.
    MACs must be lowercase unicast.
  - `inventory.schema.json`: stack id and name, host, and per VM the domain, UUID, readiness
    (`defined`, `powered_on`, `ssh_ok`), `reboot_needed` and one entry per NIC with its MAC and IP.
  - `plan.schema.json`: one row per object (`domain`, `network`, `pool`, `volume`) in one of
    six states: `create`, `conflict`, `update`, `drift`, `ok`, `delete`. A conflict row can
    name its holder (`unmarked` or the other stack id).
- `rodeo.lever.schema`: `validate(kind, doc)` returns the doc or raises `LeverSchemaError`
  with the failing paths. `load_stack(path)` reads YAML or JSON, validates, then checks what a
  schema cannot: unique VM, network and per-VM NIC and disk names, every NIC on a network of the
  stack, and the 64-char cap on `<stack>-<vm>` and `<stack>-<net>` names (a `domain:` override
  lifts it for a VM).
- `rodeo.lever.marks`: `read_mark(xml)` reads the `<lever:stack>` element (namespace
  `https://lever.example/ns/stack/1`) under `<metadata>` of a domain or network. `split_owned`
  applies the lever ownership rule: only objects whose `lever:id` equals the stack id are ours.
  Unmarked objects and other stacks' objects are foreign. The lab rule in
  `rodeo/engine/libvirt.py` (unmarked is cleanable) is unchanged and still used by labs.
- `tests/test_lever_import_lint.py`: `rodeo/lever/` may import no `rodeo.*` module outside
  `rodeo.lever`.
- `jsonschema>=4.18` in the `dev` extra and a new `lever` extra. It is imported only inside
  `validate`, so `import rodeo.lever` works without it. It stays out of the core dependencies.

### What stays out

Identity (UUID and MAC derivation), the renderer, plan, apply, destroy, the CLI, the backend
protocol and the JSONL event envelope. Those are phase 1 PR 2 and PR 3 and later phases.

### Credit

PR #346 (branch `cursor/option-a-lever-skeleton-1461`) is the prior art for the error class,
the `validate` error formatting and the import-lint test. Its identity scheme, its reuse of the
lab `rodeo:plan=` marker and its apply code were not taken, for the reasons in docs/17.
