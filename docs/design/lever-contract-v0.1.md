# Lever contract v0.1 (superseded)

v0.1 is superseded by v0.2. The current contract, the schemas and what ships are in
[lever.md](lever.md).

Why v0.1 was replaced (rodeo-lever-design docs/17, section Contract v0.1):

1. The stack had no `id`, so VM UUIDs and MACs fell back to the stack name and two hosts with
   the same stack name put the same MACs on one LAN.
2. No MAC field and nothing to derive one.
3. No host in the stack.
4. Disks and NICs were untyped objects, so the freeze froze nothing.
5. Inventory held one MAC and one IP per VM, while workshop VMs have several NICs.
6. The verb list and the skeleton in PR #346 disagreed.
7. `$id` pointed at `rodeo.dev`, a domain nobody on the team owns.
8. `open_ports` items allowed extra keys, unlike every other object.
9. Networks were bridge-only, while the plan needs NAT (with PXE), bridge and VLAN.
