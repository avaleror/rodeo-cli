# lever

lever is the infra-only provisioning core inside rodeo-cli: stacks of VMs, networks and disks on
one KVM host, described in a file and checked against libvirt. The model is rodeo-lever-design
docs/13, the plan is docs/16. `rodeo up` calls `apply` when a lab sets `provisioner: lever`, and
`rodeo clean` calls `destroy` for every lab state that holds a stack id. No bundled profile sets
the flag, so a default `rodeo up` never reaches this code.

Standing rules. The stack schema only grows: v0.2 documents stay valid and render as before.
`deployment_target: instruqt` stays on Ansible. The default provisioner stays `ansible`. While a
lever lab reuses `192.168.122.0/24`, one host runs one provisioner at a time.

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

## Phase 1 PR 2: identity and byte-stable renderer

### What ships

- `rodeo.lever.identity`, all pure functions of the stack (docs/13 Identity):
  - `LEVER_NS` = `8263e936-68fc-48ee-b7d4-88d8bed161b7`, fixed for good.
  - `vm_uuid`: `uuid5(LEVER_NS, "<stack id>/<vm>")`.
  - `nic_mac`: `0e` plus the first 5 bytes of `sha256("<stack id>/<vm>/<nic name>")`, so 40 bits
    of hash. Keyed on the NIC name, so inserting a NIC moves no other MAC.
  - `nat_bridge`: `lv` plus 10 hex of `sha256("<stack id>/<net>")`, 12 chars.
  - `new_stack_id`: a random UUID v4.
  - `resolve(stack)`: per VM the domain (`<stack>-<vm>`), UUID and NICs with network and MAC.
    `domain:`, `uuid:` and `mac:` overrides win. Domain and NAT network names over 64 chars
    raise `LeverError`, no truncation.
  - `collisions(stack)`: one readable line per UUID, MAC or domain name used twice inside the
    stack, naming every user. Overrides are checked too. The per-host check is plan's job (PR 3).
- `rodeo.lever.render`:
  - `render(stack)` returns `{path: bytes}` under `rendered/<host>/`: `domain-<domain>.xml` per
    VM and `network-<stack>-<net>.xml` per NAT network. Bridge and VLAN networks render no file.
    A bridge NIC attaches to the host bridge, a VLAN NIC to `brv<tag>` (D5 path B, host prep
    creates it).
  - Domains: `q35`, `host-passthrough` CPU, memory in MiB, virtio NICs and disks. Disks are
    `type='volume'` in pool `lever` (D6), volume `<short id>-<vm>-<disk>.qcow2`, short id = first
    8 hex of the stack id. The CD-ROM is `/var/lib/lever/images/<sha256>.iso` and, when
    `user_data` is set, a second CD-ROM `/var/lib/lever/seeds/<stack id>/<vm>.iso`, both SATA and
    read-only. `firmware: efi` renders `<os firmware='efi'>` with secure boot and enrolled keys
    off, the same choice as the Metal3 VMs in `vm.xml.j2`, and no loader or nvram path (E5).
    Boot order: a NIC keeps the number its `boot:` sets (the acceptance test pins `boot: 1`
    to order 1); the first disk and the image CD-ROM always get one too, the lowest numbers
    no NIC uses, disk first, so a `boot: 3` NIC gives disk 1, CD-ROM 2, NIC 3 as in
    `vm.xml.j2`. Serial console and VNC on 127.0.0.1.
  - NAT networks: gateway is the first address of the CIDR, DHCP range is the upper half of it,
    one static `<host>` per NIC that sets `ip:` (render fails if the IP is outside the CIDR or is
    the gateway). The optional `pxe` block (E3) adds dnsmasq options: TFTP root, and with
    `script_url` the two-stage iPXE split from `network-pxe.xml.j2`, else a plain `dhcp-boot`.
  - Both kinds carry the `<lever:stack>` mark (id, name, owner, host). `generation` and
    `spec-hash` are live-only and never rendered.
  - Bytes: a `<!-- lever schema 1 -->` header, single-quoted attributes, two-space indent, LF,
    trailing newline, stack order. Built as plain strings, no template engine, so the bytes
    depend on nothing but this module. No `<emulator>`, `<address>`, ids or `passwd`.
  - `spec_hash(bytes)` is `sha256:<hex>` of the file. `check(stack, root)` lists the paths under
    `root/rendered/<host>/` that differ, are missing or are extra.
- Golden trees in `tests/fixtures/lever/render/`: the acceptance stack and a one-node stack shaped
  like a suse-virt Harvester node (UEFI, 3 disks, 5 NICs over NAT, bridge and two VLANs).

### What stays out

Loading the XML into libvirt (PR 3 uses `test:///default` in CI), plan, apply, the per-host
collision check, the pool XML, seed ISO building, `autostart` (a libvirt flag, not XML) and any
CLI. The v0.2 schemas are unchanged. `rodeo up` and `rodeo/inventory.py` do not use any of this.

## Phase 1 PR 3: read-only plan against libvirt

### What ships

- `rodeo.lever.backend`: a `Backend` protocol with four read methods (`domain_names`,
  `domain_xml(name, inactive)`, `network_names`, `network_xml(name, inactive)`, empty string when
  the object is absent) and `LibvirtBackend(uri)`. It opens the connection with
  `libvirt.openReadOnly`, so it cannot write, and asks for `VIR_DOMAIN_XML_INACTIVE` or
  `VIR_NETWORK_XML_INACTIVE` when `inactive=True`. `libvirt` is imported on first use; without it
  the error names `libvirt-python`.
- `rodeo.lever.plan.plan(stack, backend)` returns a plan document valid against the v0.2 plan
  schema: one row per rendered domain and NAT network, plus `delete` rows.
  - `create`: no object with that name on the host.
  - `conflict`: the name is held by an unmarked object (`holder: unmarked`) or by another stack
    (`holder: <its id>`).
  - `update`: the rendered `spec_hash` differs from `lever:spec-hash` in the inactive XML. The
    diff lists the managed fields that differ; when none do, one `spec-hash: old -> new` line.
  - `drift`: hashes equal, managed fields of the rendered XML and the INACTIVE XML differ (E1).
  - `ok`: hashes and managed fields equal.
  - `delete`: on the host, marked with our id, not in the stack. Foreign leftovers are not listed.
  - Domain rows that exist carry `reboot_needed`: true when live and inactive managed fields differ.
  - Diff lines read `field: host value -> rendered value`, for example
    `memory: 8192 MiB -> 4096 MiB` (what apply would change it to).
  - In-stack UUID, MAC or domain name collisions stop the plan with an error.
- `managed(xml)` is the one normaliser both sides go through (docs/13 Managed fields, schema 1).
  Domains keep name, uuid, memory and currentMemory (converted to KiB, shown in MiB;
  currentMemory defaults to memory), vcpu, machine type (`pc-q35-*` is `q35`, `pc-i440fx-*` is
  `pc`), firmware (`efi` from `firmware='efi'` or a pflash loader, else `bios`), cpu mode, disks by
  target dev (device, bus, source, boot order, cache, io, readonly), NICs by MAC (type, source
  network or bridge, model, boot order, vlan), graphics types, serial types, tpm model and the
  mark's id, name, owner and host. Everything else is dropped: addresses, aliases, ids, emulator,
  auto controllers, NIC target and link, seclabel, loader and nvram paths (E5), generation and
  spec-hash. Networks keep name, forward mode, bridge name, IPs, DHCP range and hosts, dnsmasq
  options and the mark. libvirt's uuid, bridge MAC, stp and delay and `connections` are dropped.
- `python -m rodeo.lever plan STACK [--uri URI]` (default `qemu:///system`) prints the plan JSON
  and exits 0 when every row is ok, 2 when something would change, 1 on error. Internal only: no
  `rodeo lever` Click group until phase 4 (D7).
- Tests: `tests/test_lever_plan.py` (acceptance, fake backend that returns XML shaped the way
  libvirt reports it), `tests/test_lever_plan_extra.py` (normaliser, owner update, network delete)
  and `tests/test_lever_libvirt.py`, which skips without `libvirt-python`. It defines a small
  rendered stack on `test:///default`, stamps generation and spec-hash with `setMetadata` the way
  apply will, starts the domains, and expects only `ok` rows through `LibvirtBackend`.
- CI: one new job, `lever-libvirt`, on Ubuntu with `libvirt-dev` and `libvirt-python`. It fails
  if `libvirt` does not import, so the real-libvirt test cannot be skipped silently there.

### What the test driver needed

The test driver only knows domain type `test`, so the libvirt test swaps `type='kvm'` for
`type='test'` before define. The hash still comes from the rendered bytes and domain type is not a
managed field. Volume disks and `firmware='efi'` are defined as rendered. This was written without
a local libvirt: the CI job is the first real run, and anything else the driver refuses gets
written down here.

### What stays out

Apply, destroy, pools and volumes rows, the per-host UUID and MAC collision check, desired power
state per row, the `live | config | reboot` column and "seed changed" notes. Plan never writes to
libvirt: no define, undefine, create, destroy or setMetadata in `plan.py` or `backend.py`.

### Verified on libvirt (CI, `test:///default`)

- The rendered domain and NAT network XML defines without changes, apart from the domain type the test driver needs (`test`).
- `virDomainSetMetadata` and `virNetworkSetMetadata` take the mark element without a prefix or `xmlns` declaration (`<stack><id>...</id></stack>`) and add the namespace from the `key` and `uri` arguments. An element that declares the namespace itself fails with "failed to create a new XML namespace". Phase 3 apply must write the mark this way.


## Phase 3: apply and destroy on one host

### What ships

- `python -m rodeo.lever apply STACK [--uri URI]` and `python -m rodeo.lever destroy STACK`. Both
  print a JSON report and exit 0, or exit 1 with the error on stderr. Internal only: `rodeo up`
  and `rodeo destroy` do not call them yet (phase 4).
- `rodeo.lever.apply.apply(stack, backend, writer)` runs plan and acts on its rows:
  - any `conflict` row stops it before a single change, naming every holder.
  - `create`: define the rendered XML, stamp the mark with `setMetadata` (generation 1 and the
    spec-hash of the rendered bytes), start it.
  - `update` and `drift`: redefine the config and stamp generation + 1. A running domain keeps
    running and goes into `reboot_needed`. A running network keeps running too, since a restart
    would cut every VM on it, and goes into `restart_needed`.
  - `ok`: make sure it runs, and that a domain has the `autostart` the stack asks for.
  - `delete`: domains first, then networks, then the stack's volumes that no disk uses.
  - The report lists every action, `reboot_needed`, `restart_needed` and the observed inventory
    (v0.2 schema).
- Networks are defined before storage and domains. A network redefine keeps the UUID libvirt
  holds: rendered networks carry none, and libvirt refuses a redefine whose generated UUID differs.
- Storage: one `lever` dir pool per host at `/var/lib/lever/pool` (D6), autostarted. A disk is the
  qcow2 volume `<short id>-<vm>-<disk>.qcow2`, created once and never resized. A disk with an image
  uses the local copy as backing store. Images are fetched once to
  `/var/lib/lever/images/<sha256>.img` (`.iso` for a CD-ROM), checked against their sha256 (a bad
  file is never kept), and refused when larger than the disk.
- `user_data` is an opaque seed file the caller builds (Q9). apply copies it to
  `/var/lib/lever/seeds/<stack id>/<vm>.iso` when its content changed, and never reads it.
- `rodeo.lever.writer.LibvirtWriter` is the only read-write libvirt code. Marks go through
  `setMetadata` with `AFFECT_CONFIG`, plus `AFFECT_LIVE` on a running object.
- `destroy` removes every domain and network whose mark carries the stack id, the stack's volumes
  and its seeds directory. Unmarked objects and other stacks are never touched. The image cache
  stays, since other stacks share it.

### Verified on a real host (libvirt 11.4.0, QEMU 10.0.13, 2026-12-10)

- `setMetadata` with `AFFECT_CONFIG` changes only `<metadata>` and fires only a METADATA_CHANGE
  event, no DEFINED event. On a running domain `AFFECT_CONFIG` alone leaves the live mark stale.
- libvirt refuses a define that reuses a known UUID under another name, or a known name with
  another UUID, whether the holder runs or not. plan's `conflict` row matches that.
- A two-VM stack (cirros images, one NAT network): plan after apply is all `ok`, a second apply
  does nothing, the VMs boot from the backing image and get their fixed DHCP address. A memory
  change is one `update`, a vCPU change made by hand is `drift` and apply puts it back, removing a
  VM deletes it with its volumes. After a host reboot the autostart VM, the network and the pool
  come back and plan is all `ok`. destroy leaves nothing of the stack and nothing else changed.

### Tests

`tests/test_lever_apply.py` runs apply and destroy against an in-memory host that refuses name
and UUID clashes and makes up a UUID for an XML without one, as libvirt does.
`tests/test_lever_libvirt.py` adds apply, plan, a second apply and destroy on `test:///default`.

### What stays out

`rodeo up` on lever (phase 4), resizing a volume, live network updates (a DHCP host change could
use `virNetworkUpdate` where apply now reports `restart_needed`), multi-host stacks and the `rodeo
lever` verbs.

## Phase 4a: the provisioner flag and the hook

### What ships

- `provisioner: ansible | lever` in `rodeo-plan.yaml`, and `rodeo up --provisioner`, which saves
  the value in the plan so the root re-exec and a remote host read it too. Leaving it out means
  `ansible`, the path every lab uses today.
- `validate_config` refuses `lever` on `deployment_target: instruqt` and on every profile whose
  `lever_vms` is false. In this PR that is every bundled profile, so `lever` is opt-in and
  refused everywhere until a profile moves (4c).
- `RodeoProfile.lever_vms` and `RodeoProfile.lever_stack(cfg, stack_id)`: a profile that moves to
  lever sets the first and returns its stack (contract v0.2) from the second.
- The hook: with `provisioner: lever`, the `vms` phase runs `DeployRunner.stream_lever_vms`.
  1. Ansible's `vms` role runs with `lever_provisioned: true`. It keeps images, seeds and DNS
     and skips `storage_setup.yml`, `network_setup.yml` and `vm_setup.yml`.
  2. The profile's stack is checked against the schema and the cross-reference rules.
  3. `lever apply` creates the lab's networks, disks and VMs. Each action is one log line, and
     `reboot_needed` and `restart_needed` are warnings. A conflict or any error fails the phase.
- Phase names stay the same, so `--from vms` works. Moving a lab to lever changes the `vms`
  phase key, so its next `rodeo up` runs `vms` again. Labs on `ansible` keep their key.

### What stays out

Contract v0.3 and `rodeo clean` through `lever destroy` (4b). The first profile on lever,
`rancher-test`, with its per-VM disks left to lever (4c).

## Phase 4b: contract v0.3 and `rodeo clean` through lever

### Contract v0.3 (stack only)

- `v` takes `0.2` or `0.3`. v0.3 adds optional fields, and a v0.2 stack stays valid and renders
  byte for byte as before (the golden files did not change).
- Disk: `cache` (default `none`) and `io` (default `native`, or `threads` with a cache other than
  `none` or `directsync`, since QEMU refuses `native` there). VM: `iothread` (default true, one
  I/O thread for the VM's disks), `clock` (`tuned` by default, meaning rtc catchup, pit delay
  and no hpet, or `plain`, utc only) and `description` (free text for the domain's `<description>`).
- These match what the Ansible `vm.xml.j2` template sets today, so a VM on lever keeps the disk
  speed and clock behaviour of one made by Ansible.
- NAT network: `domain` (served only on that network, like `rodeo.lab` on `default` today) and
  `dns_hosts` (extra names, such as `virtualization.rodeo.lab`). With a domain, every VM with a
  fixed ip on the network also gets `<vm name>.<domain>`. Names for one ip share one `<host>`,
  as libvirt wants.
- `check_stack` refuses the new fields in a stack that says `v: 0.2`. plan and inventory do not
  change and stay at v0.2.
- `tests/test_lever_libvirt.py` runs apply, plan and destroy on `test:///default` with a v0.2
  stack and a v0.3 stack.

### `rodeo clean`

- Before its usual steps, `rodeo clean` hands the lab's stack id to `lever destroy`. That removes
  the domains and networks carrying the stack's mark, the stack's volumes and its seeds.
  `--all` does it for every plan with a stack id in its state.
- Every lab has a stack id since phase 2 (`rodeo/lab_inventory.py`). On a lab that never ran on
  lever, 0 objects carry the mark and the call changes nothing. A failure there is a warning
  and clean goes on, printed dim unless the plan says `provisioner: lever`.
- The stack id stays in the state, so a redeploy keeps the lab's identity
  (`test_clean_keeps_the_stack_id` in `tests/test_clean_lever.py`).
- The usual steps still run after it. They own what Ansible made.

### Host layer

With `provisioner: lever`, the NetworkManager drop-in written by `kvm_host` also leaves `lv*`
bridges to libvirt. Labs on `ansible` get the same file as before. The vars file now carries
`provisioner`.

## Network overlap check

- plan turns a NAT network row into `conflict` when another active libvirt network on the host
  overlaps its range. libvirt refuses to start such a network, and before this check apply only
  found out about it halfway through, after it had already changed other objects on the host.
- The row's `diff` names each clashing network, for example `cidr 192.168.122.0/24 overlaps
  network default (192.168.122.0/24, active)`. `holder` keeps its meaning: `unmarked` or the
  other stack id. plan stays at v0.2.
- An inactive network on the same range is fine. That is how lever labs reuse the range of
  libvirt's `default` network once the lab layer has stopped it.
- `Backend.network_active` is the one new read. Foreign networks are read once per plan.
- Host interfaces outside libvirt (a Docker bridge, the LAN) are not checked yet. That is the
  rest of step 2 of the network roadmap in `lever-plan.md`.

## Hardening after the review in #378

- An existing volume whose size differs from the disk's `size_gib` stops apply before any define,
  naming the VM, the disk and both sizes. lever still never resizes. `LibvirtWriter` gained
  `volume_capacity`.
- A conflict on an unmarked domain the stack wants now says the name belongs to a lab built
  without lever and that `rodeo clean` on that lab comes first. lever still never adopts it.
- The hook in `rodeo up` talks to the lab's own `libvirt.uri`, like the rest of the runner
  (`tests/test_lever_engine_hygiene.py` checks `qemu:///session` and a `qemu+ssh://` URI).
- lever no longer replaces libvirt-python's process-wide error handler. Missing objects already
  come back as error codes (`VIR_ERR_NO_DOMAIN`, `VIR_ERR_NO_NETWORK`).
- A mark that fails right after a define does not strand the object: the rendered XML already
  carries the mark, so the next apply sees its own object and finishes it. A test pins this.
- `autostart` is a libvirt flag, not XML, so plan does not show it and apply sets it on every
  pass. "The second apply changed nothing" means no row changed, not "no libvirt calls".

## Phase 4c: rancher-test on lever

### What ships

- Only `rancher-test` sets `lever_vms`, so `provisioner: lever` is accepted for it. `rancher`
  and every other profile still refuse it. The bundled `rancher-test` plan stays on `ansible`.
- `rodeo/lab_stack.py` builds the v0.3 stack from the plan and `build_inventory(cfg)`. Any
  profile can reuse it later by passing its own base image and seed per VM.
- What the stack holds:
  - One NAT network `lab` with the cidr and domain (`rodeo.lab`) of today's `default` network.
    `dns_hosts` carries `virtualization.<domain>` on the plan's `network.vip`, plus
    `<hostname>.<domain>` for a node whose hostname differs from its name. Lever already adds
    `<vm name>.<domain>` for every VM with a fixed ip.
  - One VM per inventory node, in node order, with the domain name, UUID, lowercase MAC and ip
    the Ansible path gives it, memory, vCPU and disk size from the plan's `resources`, and
    `rodeo:plan=<plan>` as description.
  - One `root` disk backed by the Ansible-built `downstream-base.qcow2` (a `file://` URL and its
    sha256, hashed once and kept in `downstream-base.qcow2.sha256` while size and mtime match), with `libvirt.disk_cache` / `disk_io` from the plan or `none` / `native`, and the
    Ansible-built `<vm>-cloud-init.iso` as `user_data`. A missing file is an error naming it.
  - Stack name: the plan name lowercased, other characters turned into `-`, at most 32 chars.
    Owner `rodeo`, host this machine.

### Why the identity stays

Domain names, UUIDs, MACs and the `rodeo:plan=` description are what `rodeo ssh`, `rodeo clean`
(its plan check reads the description) and start/stop already look up. Keeping them means a lab
made by lever looks like one made by Ansible to every command that is not lever.

### The Ansible side

- With `lever_provisioned`, the vms role builds the payload only: `downstream-base.qcow2`, the
  cloud-init seeds and the `/etc/hosts` lines. It skips `rancher-vda.qcow2` and the per-node
  overlays, since lever makes those disks.
- Before lever applies, the role stops libvirt's `default` network and turns its autostart off.
  It never deletes it. A host with no `default` network skips the stop, and a stop that fails
  fails the deploy. When running VMs still use `default`, the role fails first and names
  them, the way `network_setup.yml` refuses to redefine the network under running VMs.
- With `lever_provisioned`, xorriso stamps a fixed 1970 date on each seed ISO and its files,
  so the same user-data gives the same bytes and a rerun leaves lever's seeds alone.
- The boot phase no longer starts `default` on a lever lab.
- `rodeo clean` of a lever lab, once lever destroy has succeeded, turns `default`'s autostart
  back on and starts it, so an Ansible lab on the same host finds `virbr0` again. A failed
  destroy, an Ansible lab or a host without `default` leaves the network alone. When no other
  VMs remain, clean then removes `default` as it always has, and the next Ansible deploy
  defines it again.
- While both share `192.168.122.0/24`, a host runs a lever lab or an Ansible lab, never both.
- `community.libvirt.virt_net` returns right after it handles `state` and never reads
  `autostart`, so turning `default`'s autostart off is its own task. With both in one task the
  network stayed inactive with autostart on, and a reboot would start it on lever's range.
- The `--reconcile` drift check skips DHCP drift on lever labs. It read the lab's DHCP hosts
  from `default`, which holds none of them on a lever lab, so every rerun reset from `vms`.
  Memory and vCPU drift still reset `vms`.
- Preflight checks `jsonschema` on a lever lab, and `install.sh` gives KVM hosts the `[lever]`
  extra. Without it `lever apply` failed after the whole Ansible payload had run.

### Verified on bare metal (2026-12-10 and 12-11)

Host: 16 CPUs, 62 GiB, libvirt 11.4. `rancher-test` with `--provisioner lever`:

- On a host with no `default`, then on a host with libvirt's stock `default`: lever made the
  network, three volumes and three domains. Rancher was up in about 2:45 and both downstream
  clusters (`k3s-single`, `rke2-single`) went `READY` in 5 to 6.5 minutes.
- A second `rodeo up` skipped every phase, and `lever plan` was all `ok`.
- With an Ansible `rancher-test` running, a lever deploy stopped in the vms role and named the
  three VMs. Nothing on the host changed.
- After a reboot, `lever-4c-lab` came back active, `default` stayed down with autostart off,
  `libvirt-guests` restarted the three VMs, and Rancher answered 69 s after boot with both
  clusters `READY`.
- `rodeo clean` removed the domains, network, volumes, seed, images, hash cache and inventory.
  An Ansible `rancher-test` deployed on the same host afterwards worked end to end.

### What stays out

Other profiles, and making lever the default for `rancher-test`: the bundled plan stays on `ansible` until Andrés moves it.

## Contract v0.4: what a Harvester node needs

- `v` takes `0.4` as well. v0.4 adds three optional fields, and v0.2 and v0.3 stacks render byte
  for byte as before. `check_stack` refuses them in a stack that says `v: 0.2` or `v: 0.3`.
- NIC: `model`, `virtio` (default) or `e1000`. Harvester nodes on the Ansible path
  (`vm.xml.j2`) use e1000.
- VM: `start` (default true). With `start: false` apply defines, updates and marks the domain
  as usual but never starts it and never waits for it; a domain that already runs is left
  running. Harvester nodes are only defined in the vms phase, then `rodeo/engine/cluster.py`
  starts them one by one, bootstrap node first.
- VM: `serial_log`, an absolute path on the host. It renders as a second serial device of type
  `file` on port 1, with `append='on'`, after the pty serial and console. The Ansible path logs
  each Harvester node to `<serial_log_dir>/<vm>_serial.log`, and the tools that read that file
  keep working.

## Harvester labs on lever

The suse-virt profile (harvester, harvester-2n, virt-workshop, virt-workshop-2n, virt-rodeo)
sets `lever_vms`, so `provisioner: lever` is accepted off Instruqt. `rodeo/lab_stack.py` builds
the stack with the same function as rancher-test; a lab with Harvester nodes says `v: 0.4`, a
rancher-test stack stays v0.3 and byte for byte the same.

What the stack holds, matching `vm.xml.j2`:

- Each Harvester node: the inventory's domain name, UUID and size, `firmware: efi`,
  `start: false`, `serial_log` at `/var/log/libvirt/qemu/<vm>_serial.log`, one empty `root` disk
  of `disk_gb` that lever creates, five e1000 NICs on `lab` (mgmt, storage, migration, service1,
  service2, from the node's MACs; mgmt has the node IP and `boot: 2`), the Harvester ISO as
  `cdrom` and the node's config ISO as `user_data`.
- The rancher VM: root disk backed by `rancher-vda.qcow2`, seed `rancher-cloud-init.iso`,
  virtio, `start: false`.
- The `lab` network: `pxe` with the inventory's `tftp_root`, `boot_file: ipxe.efi` and
  `script_url: http://<gateway>:<http_port>/ipxe/boot.ipxe`, the options `network-pxe.xml.j2`
  writes.

What stays with Ansible: the Harvester ISO download, the config ISOs, the rancher image and
seed (vms role, all under `storage.image_dir`) and the PXE files, nginx and `ipxe.efi` (pxe_server
role). A missing file stops the stack build with a `ConfigError` naming the VM.

### Bare-metal run, virt-workshop-2n (2026-12-12)

Host 192.168.1.165 (Ryzen 7, 64 GB, images on a 2 TB SSD), `deployment_target: baremetal`, the
example plan without its AWS `provider:` and `storage.backend`. Same plan both times:

| Phase | Ansible | lever |
|---|---|---|
| vms | 5:06 | 0:58 |
| pxe_server | 0:15 | 0:13 |
| cluster | 20:27 | 18:32 |
| rancher | 1:01 | 0:53 |
| custom_scripts | 1:42 | 1:30 |
| whole `rodeo up` | 29 min | 22 min |

The vms phase is shorter because lever creates the Harvester disks without
`preallocation=metadata` and skips the OVMF copies. Harvester installed by PXE from the `lab`
network, and the serial log files filled as on Ansible.

Then, on the lever lab:

- `rodeo deploy --from vms` again: `lever: nothing to change`, every phase green.
- Host reboot: all three VMs came back running (finalise's autostart and libvirt-guests), `w2n-lab`
  active, `default` inactive, the VIP answered.
- `rodeo clean --yes`: the three domains, `w2n-lab`, the three volumes and the seeds went, and
  `default` was started and then removed as on the Ansible path.

The first run failed in the vms phase: under lever the vms role skipped building
`rancher-vda.qcow2`, which a Harvester lab's rancher VM needs (a rancher lab uses
`downstream-base.qcow2`). The role now builds it under lever when the lab has no downstream nodes.

Autostart (#399): the lab stack leaves `autostart` out, so lever's default (off) applies to a new
domain until `finalise` turns it on, as on the Ansible path. Before apply, the vms phase sets
`autostart: true` on every VM whose domain already has it, so a re-run on a finished lab that stops
before `finalise` no longer leaves the VMs without autostart.

### lever's files on the instance-store pool (#402)

On AWS the root filesystem is 10 GB and the instance-store pool is mounted only on `image_dir`.
lever's `/var/lib/lever` (base images, seeds, pool) sat on root, and copying the Harvester ISO ran
out of space. With `provisioner: lever` the kvm_host role's NVMe step now bind-mounts
`<image_dir>/lever` on `/var/lib/lever`. lever's paths do not change, so rendered XML and stack
hashes stay the same. lever also builds its pool's directory every time it starts the pool, not
only when it defines it, so a pool defined before the mount starts on the empty mounted directory.


## The full rancher profile on lever

`RancherProfile` now carries `lever_vms` and `lever_stack()`, so `rancher` and `rancher-test`
(which inherits both) accept `provisioner: lever` off Instruqt. The stack is the same as
rancher-test's: every VM boots the Ansible-built `downstream-base.qcow2` with its own seed. The
bundled plans stay on Ansible.

### Bare-metal run, rancher (2026-12-14 and 12-15)

`rodeo up --profile rancher --provisioner lever` on the bare-metal host (64 GB, libvirt 11.4.0):
six VMs, rc 0 in 13 min (vms 1:09, rancher 3:11, downstream 7:44). `k3s-single`, `rke2-single`
and the 3-node `rke2-ha` were all `READY` in Rancher.

- A second `rodeo up` skipped every phase.
- `rodeo deploy --from vms`: `lever: nothing to change`, every phase green, 1 min.
- `rodeo clean --yes`: the six domains, `lab-lab`, the six volumes and the seeds went, and
  `default` was started and then removed as on the Ansible path.

## Contract v0.5: VMs other tools own after the deploy

Two optional vm fields. A v0.4 stack stays valid.

- `reconcile: always | create` (default `always`). A `create` VM is created like any other, and
  `destroy` removes it with its volumes. After that, `apply` never redefines, resizes, starts or
  sets autostart on it, and reports `keep` instead. `plan` still shows its drift. It is for VMs
  that another tool changes once the lab is up: a student's boot disk on an edge node, sushy-tools
  and Metal3 on a telco site host.
- `tpm: true` renders a TPM 2.0 (`tpm-crb`, swtpm emulator). The host needs swtpm.

A v0.5 UEFI VM also renders `<loader type='pflash'/>`. Left to choose on its own, libvirt picked the
stateless SEV ROM (`ovmf-x86_64-sev.bin`) on openSUSE, which keeps no EFI boot entries. With the
loader type it picks `ovmf-x86_64-code.bin` with a per-VM NVRAM. v0.4 stacks (the Harvester labs)
render as before.

## suse-edge and suse-telco on lever

suse-edge: rancher and eib boot their Ansible-built `rancher-vda.qcow2` and `eib-vda.qcow2` with
their seeds (eib with UEFI). edge1 to edge4 are `reconcile: create`, UEFI, TPM, not started, with a
blank disk. `rodeo pull-edge-image` now points the node's vda at the disk it writes, since a lever
node's vda is a volume in lever's pool.

suse-telco: mgmt boots the SL Micro base image (an overlay, so Ansible no longer builds
`mgmt-vda.qcow2`) with its combustion seed. The site hosts are `reconcile: create`, UEFI, not
started, blank disk, for Metal3. The bmc role gets lever's network name as `bmc_network_name`
(never `libvirt_network_name`, which the vms role stops on lever labs). telco's boot phase leaves
`default` alone under lever.

### Bare-metal runs (2026-12-15)

suse-edge, `rancher_tls.source: rancher` (the default Let's Encrypt mode needs the host's public
IP to reach it, which a home LAN does not give): rc 0 in 9 min. `pull-edge-image --local` with a
Leap Micro image, then `virsh start edge1`: it booted from that disk with flash firmware, its own
NVRAM and a TPM, and took 192.168.122.31. `rodeo deploy --from vms`: `lever: keep domain edge1`,
edge1 still running on the student's disk, every phase green. `rodeo clean` left no domain, volume,
NVRAM or TPM state.

suse-telco, `edition: opensource`: rc 0 in 14 min, the four BareMetalHosts `available`.
`rodeo deploy --from vms`: `keep` for the four site hosts, every phase green. `rodeo clean` left no
domain, network or volume.

### Found on the way, fixed after

- `pull-edge-image` told the student to run `rodeo start edge1`, but `rodeo start` took no names
  and started only `start_order` VMs. It now takes VM names. Same on Ansible.
- `rodeo clean` had no rule for telco's files. It now stops the `rodeo-sushy` unit and removes
  `eib-telco/`, `podman-eib*/`, `mgmt-combustion.iso` and sushy's `boot-*-iso-*.img`. Same on
  Ansible.

Bundled plans on lever (2026-12-16): `suse-edge` and `suse-telco` set `provisioner: lever`.
Bare-metal run from the bundled plans, only `rancher_tls.source: rancher` (edge) and
`edition: opensource` (telco) changed: edge rc 0 in 10 min, telco rc 0 in 14 min, then
`deploy --from vms` and `rodeo clean` (0 domains left) on each. The rerun first rewrote the
eib and mgmt seeds every time: xorriso stamped the build date into both ISOs, and
`openssl passwd -6` salted mgmt's root hash at random. Under lever both ISOs now get fixed
dates and the hash a salt derived from the lab password. After that, edge reports
`lever: nothing to change`. Telco reports `keep domain` for the four site hosts, whose
definitions sushy-tools changes once the lab is up.
