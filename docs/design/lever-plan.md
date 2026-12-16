# lever plan

The short plan for lever, written against `main` on 2026-12-11. `docs/design/lever.md` is the
changelog of what shipped. This file says where it stands and what comes next.

## Where it stands

- On `main`: phase 2 (#371), phase 3 (#374), phase 4a (#375), phase 4b (#376), the network
  overlap check (#380) and the review fixes (#381). The stack schema is v0.3. v0.2 documents
  still validate and render as before.
- On lever, opt-in with `--provisioner lever`: `rancher-test` (#379), the Harvester labs (#398),
  `rancher`, `suse-edge` and `suse-telco`. Each passed a full bare-metal run.
- The bundled plans of `rancher` (`rancher-lab-config`), `rancher-test`, `virt-workshop-2n`,
  `virt-rodeo`, `virt-workshop`, `harvester-2n`, `test` (`harvester-lab-config`) and `harvester-ha`
  (`harvester-ha-config`) set `provisioner: lever` (2026-12-15), and so do `suse-edge` and
  `suse-telco` (2026-12-16). Every other bundled plan stays on Ansible, and a lab dir made
  before keeps the plan it has.

## Rules that stay

- First flip keeps the Ansible identity: domain names, UUIDs, MACs, IPs, DNS names.
- lever never adopts an unmarked object. A lab built by Ansible is cleaned with `rodeo clean`
  before the same plan moves to lever.
- The stack schema only grows. `v` accepts `0.2` and `0.3`.
- `deployment_target: instruqt` stays on Ansible for as long as the Instruqt contract runs.
- lab-in-a-box stays out. lever does not call it and does not replace it.
- A plan without `provisioner` means `ansible`. A profile's bundled plan moves to `lever` only
  after that profile's own smoke has passed and Andrés asks for it. The list is pinned by
  `test_bundled_plans_use_lever_only_where_their_smoke_passed`.
- `--provisioner ansible` (on `rodeo up`, or `lab.provisioner` in a fleet) takes a lever plan
  back to Ansible. A fleet with `lab.provisioner` unset leaves it to the profile's plan.
- While a lever lab reuses `192.168.122.0/24`, one host runs one provisioner at a time.
- Profiles that boot by PXE (`pxe_server`) come later, each with its own smoke. The `vms` hook
  as it stands leaves them out.
- Volume names stay `<8 hex>-<vm>-<disk>.qcow2` until two lever stacks share a host.
  `destroy` deletes volumes by that prefix, with no mark on them. That limit is known and open.

## Next

1. Merge #379 after Andrés's OK.
2. Pick the next profile with Andrés. Each flip is one profile, one PR, one bare-metal smoke.

## Network roadmap

One network per stack, owned by lever, declared in the stack and marked. Only the source of the
range changes over time.

| Step | What | When |
|---|---|---|
| 1 | NAT network per stack, owned by lever, range from the definition. `default` stopped (autostart off, never deleted) on lever labs | done, in #379 |
| 2 | Overlap check, reported as `conflict` | done: libvirt networks (#380) and host interfaces |
| 3 | Live updates with `virNetworkUpdate`: add or drop fixed IPs without a network restart | later |
| 4 | An `isolated` kind with no way out, next to NAT, bridge and VLAN | when a lab needs it |
| 5 | Per-host address management: lever picks ranges that never overlap and records them | when several labs share a host |
| 6 | Content reads its IPs from the facts, never from fixed addresses (architecture v2, #102) | at Raúl's pace |
| 7 | SVMM backend: lever networks map onto SVMM networks | when the SVMM API covers bridge and VLAN |

A host interface is any interface with an IPv4 address (from `ip -j -4 addr`, loopback left
out) whose name is not a bridge libvirt creates itself (a network with an `<ip>` and no bridge-mode
forward) or this stack's own NAT bridge. A bridge-mode network on br0 still counts. A
clash with one is a `conflict` with holder `host`.
A remote libvirt URI (`qemu+ssh://host/system`) skips the host-interface check.

## Architecture v2

v2 (#102) stays Raúl's and stays the frame. The `vms` hook in `DeployRunner` is where lever and
v2 meet. lever's inventory joins v2's facts once there is a single inventory file (below).

## Two inventories

- `apply()` returns an inventory built from the live domain XML plus the IP copied from the
  stack, never from a DHCP lease. `readiness` is `powered_on` or `defined`. The schema value
  `ssh_ok` is unused.
- `rodeo/lab_inventory.py` writes `~/.rodeo/state/<plan>.inventory.json` from `build_inventory`
  and libvirt. The IP is the definition's IP. Nothing reads the file.
- Later phases use the stack id in the lab state file, and never the JSON file.
- A later task may have the hook keep `apply()`'s inventory and stop writing the other one for
  lever labs. Until then neither feeds the player or the portal.
