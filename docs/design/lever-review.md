# Lever review — work from this file

Status: instructions for the next coding session. Written 2026-12-10.
Base: `origin/main` at `79f27be` (`feat(lever): contract v0.3 and rodeo clean through lever destroy`, PR #376).
Reader: the agent that continues lever. Do the tasks below. Do not re-decide them.

This file wins over `docs/design/lever-plan.md` and `docs/design/unified-plan.md` where they disagree. Those two files live only on branch `docs/lever-plan` at `7eadcfd` (2026-12-10 11:09 +0100). They describe the tree from before phase 3, 4a and 4b landed. `docs/design/lever.md` on `main` is the changelog of what shipped. Its opening paragraph is stale. Fix that in task T7. Do not add this file to `mkdocs.yml`.

The reviewer read the code and the docs. The reviewer did not re-run pytest and did not repeat the libvirt 11.4 host check. Treat the host note in `docs/design/lever.md` (phase 3, "Verified on a real host") as the implementer's record, not as a new measurement.

## How to use this file

1. Read "Decisions already made" and "Do not touch". Do not reopen them.
2. Do T1–T5 on a branch cut from current `origin/main`, one PR, no profile flip.
3. Do T7 in that same PR if it stays docs-only, or in a docs PR that merges first.
4. Do not merge the existing local 4c branches. After T1–T5 are on `main`, redo the `rancher-test` flip as T6, from current `main`, on a clean host.
5. Stop after T6's code is ready for a bare-metal smoke. Do not launch AWS. Do not flip a second profile.

## Decisions already made

| ID | Decision |
|---|---|
| D1 | First flip is `rancher-test` only (`type: rancher-test`). Not `rancher`, not Harvester, not telco, not edge. |
| D2 | That flip keeps the Ansible lab's domain name, UUID, MAC, IP and DNS names. Do not drop the hand-pinned MACs in the flip PR. |
| D3 | Never adopt an unmarked libvirt object. An Ansible lab that already occupies those domain names must be `rodeo clean`'d first. Say so in the error. |
| D4 | Stack schema stays additive. `v` accepts `"0.2"` and `"0.3"`. A v0.2 stack stays valid and renders as the golden files render it. Do not freeze the world back to v0.2-only. |
| D5 | `deployment_target: instruqt` stays on the Ansible path for as long as the Instruqt contract runs. `provisioner: lever` on that target stays a `ConfigError`. |
| D6 | `lab-in-a-box` is untouched. lever does not call it and does not replace it. |
| D7 | Default `provisioner` stays `ansible`. No bundled `rodeo-plan.yaml` sets `lever` until that profile's own smoke has passed. |
| D8 | While lever's lab network uses `192.168.122.0/24`, one host runs one provisioner at a time. Do not describe the two paths as able to serve two live labs on one host. |
| D9 | Do not add an SVMM backend, a second package, or a write-side `Backend` protocol. |
| D10 | Do not change the 8-hex volume prefix until two lever stacks must exist on one host at the same time. |
| D11 | `pxe_server` still builds its own network. Profiles that boot by PXE are not in this hook. |
| D12 | Architecture v2 (PR #102, Raúl) stays the frame. Do not edit his PR to land lever. The hook in the `vms` phase is the meeting point. |
| D13 | A phase that changes default deploy behaviour does not merge in an event week. T1–T5 do not change a default `rodeo up`. |

## Do not touch

- PXE chain, etcd join gap, Rancher API call order.
- `rodeo/data/ansible/roles/kvm_host/tasks/libvirt.yml` beyond the conditional `lv*` line already on `main`. Ansible must keep emitting the previous NetworkManager file.
- `rodeo/data/ansible/roles/vms/tasks/network_setup.yml`, `storage_setup.yml`, `vm_setup.yml`, and `roles/vms/templates/vm.xml.j2`, except a `when: not lever_provisioned` guard that leaves the Ansible task body as it is.
- `rodeo/engine/libvirt.py` name-hint cleanup. lever's mark rule is separate and stricter.
- Instruqt finalise skip.
- Fleet, claim portal, player, virt-rodeo chapter fixes. Those landed the same day and are not this work.
- `rodeo/lever/` import lint. lever still imports no `rodeo.*` outside `rodeo.lever`.

## What is on main

`origin/main` `79f27be`. Local checkout `/home/roboto/GitHub/rodeo-cli` was behind that commit when this file was written. Branch from `origin/main`, not from that stale checkout.

| Commit | PR | What shipped | Default `rodeo up` |
|---|---|---|---|
| `59b03de` | #371 | Phase 2. `rodeo up` writes `~/.rodeo/state/<plan>.inventory.json` and stores `lever.stack_id` in the lab state. The id survives `rodeo clean`. | Writes one extra file. Nothing reads it. A write failure is a warning. |
| `1cc1560` | #374 | Phase 3. `python -m rodeo.lever apply\|destroy STACK`. | Not called. |
| `b3d1075` | #375 | Phase 4a. `provisioner: ansible\|lever` and `rodeo up --provisioner`. Hook: `DeployRunner.stream_lever_vms`. | Flag refused. Every bundled profile has `lever_vms = False`. |
| `79f27be` | #376 | Phase 4b. Stack schema v0.3. `rodeo clean` calls `lever destroy` first. | Clean opens libvirt when a state file has a stack id. No marks means no delete. Failure is a dim warning unless the plan says `provisioner: lever`. |

Phase 3 record, from `docs/design/lever.md`, libvirt 11.4.0, QEMU 10.0.13, 2026-12-10, host notes under `rodeo-bm-tests/lever-phase3`:

- `setMetadata` with `AFFECT_CONFIG` changes only `<metadata>` and does not emit `DEFINED`.
- On a running domain, `AFFECT_CONFIG` alone leaves the live mark stale. Marks on a running object use `AFFECT_LIVE` as well.
- libvirt refuses a define that reuses a known UUID under another name, or a known name under another UUID.
- A rendered network has no UUID. Redefine must keep the UUID libvirt already stored (`apply._keep_uuid`).
- Two cirros VMs, one NAT network: plan after apply is all `ok`, second apply does nothing, fixed DHCP address is served, a memory change is one `update`, a hand-edited vCPU is `drift` and apply puts it back, reboot brings back the autostart VM, the network and the pool, destroy removes the stack and nothing else.

Cloud deploys (`aws`, `gcp`, `remote`) run `rodeo up` on the host via `rodeo/providers/remote_up.py`. `qemu:///system` on that host is the right default. It is still wrong to hardcode the URI. See T2.

## What is not on main

Do not cherry-pick these. They are recorded so the next session does not rebuild them by merging the old branches.

| Branch | Tip | Worktree | Problem |
|---|---|---|---|
| `slow/lever-rancher-stack` | `035277a` | `/home/roboto/GitHub/rodeo-cli-lever.slow/lever-rancher-stack` | Sets `lever_vms = True` on `RancherProfile`. That class is the parent of `RancherTestProfile`. Both `type: rancher` and `type: rancher-test` would flip. |
| `slow/lever-vms-payload` | `7ab6ca9` | `/home/roboto/GitHub/rodeo-cli-lever.slow/lever-vms-payload` | Stops libvirt's `default` network with `failed_when: false` and `autostart: false`. Rewrites the Ansible Rancher resize task from `command` to `shell` even though lever skips it. |
| `docs/lever-plan` | `7eadcfd` | `/home/roboto/GitHub/rodeo-cli-lever-plan` | Plan text from 11:09. Stale against `79f27be`. |
| `lever/integration` | `c23dd4e` | `/home/roboto/GitHub/rodeo-cli-lever` | Integration branch. Contains `main`, plus the pre-cherry-pick phase 2 and 3 commits. Do not cut the next PR from the duplicate commits. |

`lever/integration` is an ancestor of the merged work only through later merges. Phase 2 and 3 on `main` are cherry-picks (`59b03de` from `494d595`, `1cc1560` from `8567f09`). Merging `slow/lever-rancher-stack` or `slow/lever-vms-payload` into `main` drags those original commits back. Cut a new branch from `origin/main` and copy the useful parts across by hand.

Useful part of `035277a` to copy later, in T6, not now:

- `rodeo/lab_stack.py` builds a v0.3 stack from `build_inventory`: same domain (`domain_name`), same UUID, same MAC, same IP, disk cache and io from `cfg["libvirt"]`, DNS domain and `dns_hosts` including `virtualization.<domain>`.
- `RancherTestProfile.lever_stack` points at `images / "downstream-base.qcow2"` and `images / f"{vm}-cloud-init.iso"`.

Drop from that commit: `lever_vms = True` on the parent class, and hashing the whole qcow2 on every `rodeo up`.

Useful part of `7ab6ca9` to copy later, in T6:

- `when: not (lever_provisioned | default(false) | bool)` on the per-VM disk tasks in `rancher_image.yml` and `downstream_image.yml`.
- Payload tasks still run: base image build, seed ISO build, DNS.
- Boot phase does not start libvirt's `default` network when `provisioner` is lever (`DeployRunner` boot path around the old "Ensuring libvirt network (virbr0) is up").

Drop from that commit: `failed_when: false` on the stop-default task, and the `command` to `shell` rewrite of "Resize Rancher VM disk". Add the `when` guard to the existing `command` task. Leave its size check where it is.

## Keep

These are in good shape. Do not refactor them while doing T1–T6.

- Import boundary. `tests/test_lever_import_lint.py`. `rodeo/lever/` may import only `rodeo.lever*`.
- Read/write split. `LibvirtBackend` uses `openReadOnly`. `LibvirtWriter` is the only read-write libvirt code. Plan never defines, undefines, creates, destroys or calls `setMetadata`.
- Conflict before write. `apply` collects every `conflict` row and raises `LeverError` before `define_network`.
- Ownership. `marks.read_mark` / `split_owned`. Ours only when `lever:id` equals the stack id. Unmarked and other stacks are foreign. Stricter than `rodeo/engine/libvirt.py`, which may clean unmarked lab domains. Leave that lab rule alone.
- Identity. `identity.resolve`: `uuid5(LEVER_NS, "<stack id>/<vm>")`, MAC `0e:` plus 5 bytes of sha256, NAT bridge `lv` plus 10 hex. Overrides `domain`, `uuid`, `mac` win. `LEVER_NS` is `8263e936-68fc-48ee-b7d4-88d8bed161b7` and stays fixed.
- Renderer. Byte-stable XML, golden trees in `tests/fixtures/lever/render/`. v0.3 fields are optional. v0.2 output did not change.
- Schema. `stack.schema.json` `$id` `https://lever.example/schema/stack/0.3`, `"v": { "enum": ["0.2", "0.3"] }`. `check_stack` rejects v0.3 fields on a document that says `v: "0.2"`, rejects `io: native` unless cache is `none` or `directsync`, rejects `dns_hosts` without `domain`.
- Image cache. `media.ensure_image` writes a temp file, checks sha256, `os.replace`s into `/var/lib/lever/images/<sha256>.<suffix>`. A bad checksum is never kept. Trusting an existing file by that name is acceptable. Do not re-hash multi-GB images on every apply.
- Seeds. `place_seed` copies `user_data` and does not parse it.
- Apply order. Networks, then storage, then domains, then deletes (domains before networks), then unused volumes. A later failure can be retried when the object was marked.
- Flag gate. `config._validate_provisioner`. Unknown value, `instruqt`, and `lever_vms is False` are `ConfigError`. `rodeo up --provisioner` writes the key into the lab plan so the root re-exec and the remote host see it.
- Phase key. `runner.py` uses `f"{key}|lever"` so a lab that moves to lever runs `vms` again. Moving back to ansible changes the key again.
- Clean. `commands/clean.py` `_destroy_lever_stacks`. Mark match only. Missing pool is a `LeverError` swallowed into an empty volume list. Ansible cleanup still runs afterwards.
- NetworkManager drop-in. The `lv*` suffix is jinja, only when `provisioner == 'lever'`.
- `autostart` is a libvirt flag, not XML. Plan does not show it. Apply sets it on every pass. Leave that. Mention it in the doc task so "second apply did nothing" is not read as "apply made no libvirt calls".

## Change before any profile flips

Do T1–T5 together. No `lever_vms = True` in this PR. No edit to a bundled `rodeo-plan.yaml`.

### T1. Define and mark must not leave an unmarked object

Files: `rodeo/lever/apply.py` (`apply`, the network loop and the domain loop), `rodeo/lever/writer.py`.

Current: `define_network` / `define_domain`, then `mark_network` / `mark_domain`. If the process stops between them, the object exists with no `<lever:stack>` mark. The next `plan` returns `state: conflict`, `holder: unmarked` (`plan._row`). `apply` then raises and changes nothing. The lab is stuck. `rodeo clean` will not remove it either, because destroy only deletes marked objects. The Ansible name-hint cleaner might, which is a second problem, not the fix.

Required:

- A failed mark after a define this call just performed must not survive as a foreign object.
- Preferred: if `setMetadata` fails, undefine the object this call just defined, then raise the original error. Do this for networks and domains.
- Do not adopt unmarked objects that were already on the host before this call. D3 stands. The adopt path is only for the object this process defined in this call, and only as rollback.
- Add a test in `tests/test_lever_apply.py` where mark raises after define. The fake host must end with no domain and no network of that name, and the error must still propagate.

Done when: that test fails on today's code and passes after the change. Existing apply tests still pass. Plan still reports a pre-existing unmarked domain as `conflict` and apply still refuses it.

### T2. Use the lab's libvirt URI

File: `rodeo/engine/runner.py`, `DeployRunner.stream_lever_vms`. Today:

```python
uri = "qemu:///system"
```

The rest of the runner uses `self.cfg.get("libvirt", {}).get("uri", "qemu:///system")` (see the boot helper further down the same file). `config.py` allows `qemu:///system`, `qemu:///session`, and a `qemu+ssh://` URI.

Required: the hook and any new lever call from the engine use that same expression. `commands/clean.py` already reads the URI from the plan. Do not hardcode a second one.

Done when: a test with `libvirt.uri` set to `qemu:///session` shows `LibvirtBackend` and `LibvirtWriter` constructed with that URI. Default plans still pass `qemu:///system`.

### T3. Stop installing a process-global libvirt error handler

File: `rodeo/lever/backend.py`, `_libvirt`.

Current: every call runs `libvirt.registerErrorHandler(lambda _ctx, _err: None, None)`. That replaces the process handler. Later libvirt-python use in the same `rodeo up` loses stderr errors.

Required: do not call `registerErrorHandler`. If a test needs silence, silence only around the lever call and restore the previous handler before returning. Prefer deleting the call. Lookup of a missing domain already uses `VIR_ERR_NO_DOMAIN` and returns `""`.

Done when: `_libvirt` no longer calls `registerErrorHandler`. `tests/test_lever_libvirt.py` still passes on a machine with `libvirt-python`. If CI's `lever-libvirt` job is the only place that imports libvirt, say so in the PR and do not skip it.

### T4. Refuse a disk size the volume does not have

Files: `rodeo/lever/plan.py` (`managed` / `_domain`), `rodeo/lever/apply.py` (`_storage`), `rodeo/lever/writer.py`.

Current: a volume is created once and never resized (`_storage` returns early when `vol in have`). The managed disk line is device, bus, source, boot, cache, io, readonly. It does not include capacity. Changing `size_gib` leaves the plan row at `ok`.

Required for this PR: if the volume exists and its capacity differs from `size_gib`, `plan` or `apply` fails with `LeverError` that names the VM, the disk, the have-size and the want-size. Do not resize. Do not ignore.

Done when: a unit test with an existing volume of a different GiB fails apply (or plan) and does not call `create_volume`. Equal size still skips create. Missing volume still creates.

### T5. Say "clean the Ansible lab" when the name is ours and the mark is absent

Files: `rodeo/lever/apply.py` (the conflict `LeverError`), and the plan row only if the message needs data the row does not have.

Current message:

```text
conflict, nothing changed: domain <name> is held by unmarked
```

Required: keep refusing the apply (D3). If the holder is `unmarked` and the name is one this stack wants to own, add one sentence: this name belongs to a lab built without lever; run `rodeo clean` on that lab before `provisioner: lever`. Do not mention lever internals (`holder`, `mark`) as the only text.

Done when: a test on a fake host that already has an unmarked domain with the stack's domain name gets that sentence and performs no define. A conflict with another stack id still names that id and still performs no define.

## T6. First flip, after T1–T5 are on main

Cut from `origin/main` after the T1–T5 PR has merged. One profile. One PR.

### T6.1 Who flips

Set `lever_vms = True` and `lever_stack()` on `RancherTestProfile` only (`rodeo/profiles/rancher_test.py`).

Do not set them on `RancherProfile`. `get_profile("rancher")` must keep `lever_vms is False`. `get_profile("rancher-test")` becomes `True`.

Do not set `provisioner: lever` in `rodeo/data/examples/rancher-test/rodeo-plan.yaml`. The smoke passes `--provisioner lever` or a copy of the plan. The bundled default stays `ansible` until Andrés accepts the smoke and asks for the default to move. That default move is not this PR.

### T6.2 Stack contents

Port the idea of `rodeo/lab_stack.py` from `035277a`, with these changes:

- Build the v0.3 stack from `build_inventory` so domain, UUID, MAC and IP match the Ansible lab (D2).
- Disk `cache` and `io` come from `cfg["libvirt"]`, with the same defaults `check_stack` already enforces (`none` / `native`, or `threads` when cache is not `none` or `directsync`).
- NAT network `lab` uses the inventory CIDR and domain. Include `dns_hosts` for the VIP name `virtualization.<domain>` and for node hostnames that differ from the VM name.
- `description` may carry `rodeo:plan=<plan>`. lever does not read it back.
- Do not sha256 the qcow2 inside `lab_stack` on every call. `media.ensure_image` already verifies by hash once. Pass a `file://` URL only after a hash that is cached on disk (store the hash next to the image, or hash once when the file mtime changes). Applying a lab must not read the whole base image twice.
- `user_data` is the seed path the vms role already wrote. `check_stack` runs after the role, so the file exists. If it does not, `LeverError` / `ConfigError` names the VM and the path.

`lab_stack` lives outside `rodeo/lever/` because it imports `rodeo.inventory` and `rodeo.engine.libvirt`. That keeps the import lint intact.

### T6.3 Ansible payload

When `lever_provisioned` is true, the vms role still builds the base image, the per-VM seed, and DNS. It does not create per-VM overlay disks, the libvirt network, the storage pool, or the domains. Those three skips are already in `roles/vms/tasks/main.yml` on `main`.

Add `when: not (lever_provisioned | default(false) | bool)` only on:

- `rancher_image.yml`: "Build Rancher VM disk", "Get Rancher disk virtual size", "Resize Rancher VM disk".
- `downstream_image.yml`: "Create downstream node disks".

Leave the resize task as `ansible.builtin.command`. Do not convert it to `shell`.

Stopping libvirt's `default` network: lever's `rancher-test` network reuses `192.168.122.0/24`, and libvirt will not run two active NAT networks on that range. The stop belongs in this PR, not in T1–T5.

Required behaviour:

- Run only when `lever_provisioned` is true.
- `autostart: false` is a host change that outlives the deploy. The task must succeed or fail visibly. Do not set `failed_when: false`. A host that has no network of that name is success, not a swallowed error. Distinguish "absent" from "failed to stop".
- `DeployRunner`'s boot path must not start `default` again later in the same lever deploy. That is the `stream_boot` change in `7ab6ca9`. Port the behaviour, not the branch.
- Document D8 in `docs/design/lever.md`: a host cannot have a live Ansible lab and a live lever lab together while they share this CIDR. `rodeo clean` of the lever lab does not by itself turn `default` autostart back on. Say what the operator runs to restore it (`virsh net-autostart default` and `virsh net-start default`) or restore it in lever destroy when this stack was the one that stopped it. Pick one and test it. Prefer restore-on-destroy so a failed experiment does not leave the Ansible path without `virbr0`.

### T6.4 Smoke the PR does not pretend to have run

The PR is not done because unit tests pass. Done for merge requires a bare-metal run Andrés starts:

1. Host with no lab domains and no active `default` conflict. Not an in-place conversion of a running Ansible lab.
2. `rodeo up --profile rancher-test --provisioner lever`.
3. Rancher answers, the profile checks pass, a second `rodeo up` reports no infra change.
4. `rodeo clean` removes lever domains, networks, volumes and seeds, and leaves foreign domains.
5. An Ansible `rancher-test` on a fresh run still works after that clean (D8 restore).

Do not launch AWS for this profile. It fits on the 64 GB host. Do not flip `suse-edge` or anything below it in the old phase-4 table.

### T6.5 Tests that must exist before the smoke

- `get_profile("rancher").lever_vms is False`. `get_profile("rancher-test").lever_vms is True`.
- `provisioner: lever` with `type: rancher` is still a `ConfigError`. With `type: rancher-test` it passes validation.
- `type: rancher-test` and `deployment_target: instruqt` is still a `ConfigError`.
- The stack from a fixture plan uses the inventory UUID, MAC and domain, not `identity.vm_uuid`, when those fields are present on the node.
- Building the stack does not read the base image twice. Assert the hash helper is called once, or that a warm cache short-circuits.
- Payload `when` tests: disk tasks skipped under `lever_provisioned`, seed and DNS tasks still run, Ansible path unchanged. You can reuse the shape of `tests/test_lever_vms_payload.py` on the old branch. Drop the assertion that `failed_when: false` is present.
- Hook still calls apply only after the vms role returns 0.

## T7. Make the docs match main

Do this in the T1–T5 PR or in a docs-only PR that merges before T6. Edit files on `main`. Do not try to fast-forward `docs/lever-plan`. That branch's history and `main` have diverged. Copy the corrected text forward.

### `docs/design/lever.md`

- Replace the opening that says nothing calls this code. `rodeo up` calls `apply` when `provisioner` is lever. `rodeo clean` calls `destroy` for every state file that has a stack id. No bundled profile sets the flag.
- Leave the phase 1–4b sections as a changelog. Add one line under phase 4a: the hook discards `apply()`'s `inventory` and then `lab_inventory.write_from_libvirt` writes a different file.
- State D4, D5, D7, D8.
- State that `autostart` is applied even when every plan row is `ok`.

### Replace the stale plan

Bring a short plan onto `main` as `docs/design/lever-plan.md`. Do not paste the 11:09 file unchanged. The replacement states:

- Phases 2, 3, 4a and 4b are on `main` at `79f27be`. v0.3 is the stack schema. v0.2 documents still validate.
- Next code is T1–T5, then the `rancher-test` flip (T6), then stop.
- First flip keeps Ansible identity (D2) and starts from a clean host (D3).
- One provisioner per host while the CIDR is shared (D8).
- `pxe_server` profiles are later, each with their own smoke, not part of the `vms` hook as it stands.
- Instruqt and lab-in-a-box stay out (D5, D6).
- Volume names stay `<8 hex>-<vm>-<disk>.qcow2` until two lever stacks share a host (D10). `destroy` deletes volumes by that prefix, not by a mark. Say that limit in the plan so nobody treats it as finished design.
- Delete the "Decisions for Andrés" table. F1–F3 already shipped. F5's flip order is superseded by D1.
- Delete "schemas stay at v0.2" and "nothing in `rodeo up` calls lever".
- `unified-plan.md` is not on `main`. Do not resurrect it in this PR. If a paragraph is still needed for Raúl, one short note in the new plan is enough: v2 stays his, the `vms` hook is the meeting point, lever inventory is not part of the facts until one file exists (T7 inventories below). Do not edit PR #102.

### Two inventories

Say this in both docs, in these words:

- `apply()` returns an inventory built from the live domain XML plus the IP copied from the stack. It is not a DHCP lease. `readiness` is `powered_on` or `defined`. The schema value `ssh_ok` is unused.
- `rodeo/lab_inventory.py` writes `~/.rodeo/state/<plan>.inventory.json` from `build_inventory` and libvirt. The IP is the definition's IP. Nothing reads the file. The module docstring points at `docs/design/lever-plan.md`, which is not on `main` until this task adds it.
- The stack id in the state file is the value later phases use. The JSON file is not.

Do not make the player or the portal read either inventory in this work. Do not delete the phase 2 file. A later task, not this one, may switch the hook to persist `apply()`'s inventory and stop calling `write_from_libvirt` for lever labs.

### `CONTEXT.md` and `docs/architecture.md`

Do not rewrite them in this PR. `CONTEXT.md` still says three engines and is already wrong about telco, `kvm-hosts` and lab-in-a-box. That is a separate doc debt. `docs/architecture.md` still describes the Ansible path, which is what a default `rodeo up` runs. Leave the public guide until a profile defaults to lever.

## Tests to run

From a checkout of the PR branch, with the repo venv:

```text
python -m pytest tests/test_lever_apply.py tests/test_lever_plan.py tests/test_lever_plan_extra.py tests/test_lever_render.py tests/test_lever_render_extra.py tests/test_lever_contract.py tests/test_lever_contract_extra.py tests/test_lever_provisioner.py tests/test_lever_import_lint.py tests/test_clean_lever.py tests/test_lab_inventory.py -q
```

T6 also runs `tests/test_lever_vms_payload.py` once that file exists on the new branch.

Before merge of T1–T5, run the full suite the repo already runs in CI, including `lever-libvirt` if the job is available locally. Do not weaken a test to go green. Do not skip `test_lever_libvirt.py` in CI.

A green unit run is not the T6 smoke. The smoke is the bare-metal list in T6.4, and Andrés starts it.

## Out of scope

- Setting `provisioner: lever` as the default for any profile, including `rancher-test`.
- Flipping `suse-edge`, `virt-workshop`, `virt-workshop-2n`, `harvester`, `harvester-2n`, `virt-rodeo`, `suse-telco`, `smlm-workshop`, `rancher`.
- Deleting `vm_setup.yml`, `storage_setup.yml`, or name-hint discovery.
- PXE network inside lever.
- Resizing a volume. T4 only refuses a mismatch.
- Reading DHCP leases. Recording `ssh_ok`.
- Lengthening `identity.short_id` (D10).
- SVMM, a separate lever package, multi-host stacks, lever-managed EC2 or GCE hosts (D9).
- Editing PR #102 or `rodeo/engine/base.py` for architecture v2.
- AWS, fleet, portal, player, virt-rodeo chapter content.
- The unmerged player fix `fix/player-check-spinner-next-setup`.

## Task checklist

- [ ] T1 Rollback when mark fails after define. Test: unmarked leftover does not remain.
- [ ] T2 `stream_lever_vms` uses `cfg["libvirt"]["uri"]`.
- [ ] T3 No process-global `registerErrorHandler`.
- [ ] T4 Existing volume whose size differs from `size_gib` is an error. No resize.
- [ ] T5 Unmarked domain this stack wants: error tells the operator to `rodeo clean` first. Apply still changes nothing.
- [ ] T7 `lever.md` opening matches `main`. New `docs/design/lever-plan.md` on `main` matches this file. Two inventories named in both docs.
- [ ] T6 only after T1–T5 have merged. `RancherTestProfile` only. Identity preserved. Single image hash. `default` network stop is visible and restored. Bundled plan stays `ansible`. Smoke is bare metal, clean host, Andrés runs it.
