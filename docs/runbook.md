# Operations runbook

Quick reference for diagnosing and recovering from problems in a deployed rodeo lab. Each section starts with how to confirm the problem and then covers the fix.

---

## Deploy failed mid-pipeline

**Confirm:** `rodeo status` shows a red phase. The terminal output has an error message.

**Fix:** identify the failed phase and resume:

```bash
rodeo status                      # find the last failed phase
rodeo deploy --from <phase>       # resume from there
```

If you are not sure what changed, force a full re-run of the failed phase:

```bash
rodeo deploy --from kvm_host --force   # re-run everything from phase kvm_host
```

**Look back at a run:** every deploy appends its events to
`<lab>/.rodeo/events.jsonl` (mode 0600), one JSON object per line, with known
secret values masked:

```bash
jq -r 'select(.kind=="PhaseFailed") | "\(.phase) rc=\(.rc) \(.text)"' .rodeo/events.jsonl
```

Schema v0: `ts` (Unix time), `lab` (lab realpath), `phase` (null before the
first phase), `kind` (`PhaseStarted`, `PhaseSkipped`, `PhaseDone`,
`PhaseFailed`, `LogLine`, `ProgressUpdate`, `DeployComplete`), `text` (log
line, failure message, skip reason or progress step), `rc` (PhaseFailed only),
`elapsed` (seconds, PhaseDone and ProgressUpdate) and `v` (0). At 10 MB the
file moves to `events.jsonl.1`, replacing the older one. rodeo writes it
relative to the lab's directory and refuses a symlink or hard link there; a
write that fails is logged once and never stops the deploy.

---

## Harvester install appears stuck: stuck vs timed out

**Context:** the `cluster` phase waits up to 60 minutes for the Harvester VIP to come up. On nested KVM this can take 45–90 minutes. The question is whether the install is still making progress or has genuinely hung.

**Step 1: check the heartbeat file:**

```bash
cat ~/.rodeo/logs/<lab-name>-heartbeat.txt
```

rodeo writes this file every 5 minutes during the VIP and node-ready waits. It records VM states and elapsed time. If the file exists and the timestamp is recent (< 6 min old), the deploy is alive. If the file is missing or stale, the host process may have died.

**Step 2: check VM states:**

```bash
virsh list --all
```

- All `running` = install in progress (normal). Watch `rodeo logs harvester1` for kernel/installer output.
- All `shut off` = installer exited early. Check the serial log for the error:

```bash
rodeo logs harvester1
```

- Any `paused` = memory pressure on the host. Free RAM or add swap, then `virsh resume <vm>`.

**Step 3: distinguish a stuck install from an Instruqt session timeout:**

Instruqt terminates the GCP lab VM (not just the browser session) after the platform-configured idle timeout. If the lab VM is gone, there is no reconnecting, the install cannot have "hung" because the host no longer exists.

Signs the lab was terminated (not stuck):
- `virsh list --all` fails with "failed to connect to the hypervisor"
- SSH to the Instruqt host times out entirely
- The heartbeat file is missing or from a previous run

Signs the install is genuinely stuck:
- VMs are `running`, heartbeat is fresh, but serial log has not scrolled for > 15 minutes
- Serial log shows a repeating error (disk full, interface not found, etcd election loop)

**Common install hang causes:**

| Symptom in serial log | Cause | Fix |
|---|---|---|
| `no network interface found` or hangs at network config | Interface name mismatch: installer got a config naming `eth0` but kernel uses `ens3` | Wipe VMs (`rodeo deploy --from vms --force`) and redeploy |
| `curl: (7) Failed to connect` to config URL | nginx not running or virbr0 not up | Check nginx: `rodeo ssh <host> -- sudo systemctl status nginx` |
| Disk full / `containerd` errors | VM disk too small (Elemental's persistent partition floor is a fixed 150 GiB) | Redeploy with `disk_gb: 320` in plan |
| `etcd` election loop, node never joins | Rapid join race on 3-node setup | Increase `etcd_join_gap_seconds` in `definition.yaml` (default: 90) |

---

## Harvester VIP not responding

**Symptom:** the `cluster` phase times out waiting for `192.168.122.10:443`.

**Confirm:**

```bash
rodeo logs harvester1   # is the installer still running?
```

If the log is still progressing (you see kernel messages or the Harvester installer), wait: on hosts with slower disks it can take 45–90 minutes on nested KVM.

If the log is stuck or empty:

```bash
rodeo ssh harvester1              # connect to the node
sudo journalctl -u rke2-server -f # check RKE2 status
```

**Common causes and fixes:**

| Cause | Fix |
|-------|-----|
| Disk too small | Clean and redeploy with `disk_gb: 320` in the plan |
| Not enough RAM | `rodeo doctor` to check; free up RAM or use a smaller profile |
| `pxe_server` served wrong config | Check nginx logs: `rodeo ssh <host> -- sudo journalctl -u nginx` |
| etcd join race | The 90s `etcd_join_gap_seconds` prevents this; check if it was reduced |

---

## Host port-forward not working (host:8443 / host:30002)

**Symptom:** `https://<host>:8443` times out from outside, but `https://192.168.122.10:443` works from inside the host.

**Confirm:**

```bash
# On the host:
sudo nft list table ip libvirt_network   # look for the guest_input chain
```

If the `guest_input` chain has a `reject` rule but no `ct status dnat accept` rule before it, the libvirt hook is missing or did not fire.

**Fix:**

```bash
sudo /etc/libvirt/hooks/network default started   # re-apply the DNAT rule
```

If the hook file is missing (e.g. after a `kvm_host` phase that did not complete):

```bash
rodeo deploy --from kvm_host --force   # reinstalls the hook
```

---

## Secrets not resolved

**Symptom:** deploy fails immediately with `unresolved credential` or `empty password`.

**Fix:**

```bash
# Regenerate secrets
rodeo init --force
# Then retry deploy
rodeo deploy --from kvm_host --force
```

Or edit `~/.rodeo/secrets.yaml` directly and add the missing keys.

---

## "python3-lxml not found" error

**Symptom:** the `vms` Ansible phase fails with a missing `lxml` module error.

**Fix:**

```bash
sudo rodeo install-deps   # installs python3-lxml alongside other host packages
```

Then resume:

```bash
rodeo deploy --from vms
```

---

## VM stuck in `paused` state

**Confirm:**

```bash
virsh list --all   # shows STATE = paused
```

**Fix:**

```bash
virsh resume <vm-name>
# or via rodeo:
rodeo restart <vm-name>
```

If it re-pauses immediately, check host RAM: the hypervisor pauses VMs when memory pressure is critical.

---

## etcd member broken (one node lost)

This happens if a Harvester VM was force-deleted or its disk corrupted while the cluster was running.

**Confirm from a healthy node:**

```bash
rodeo ssh harvester2
# Inside the VM:
ETCD_CERT=/var/lib/rancher/rke2/server/tls/etcd
crictl exec $(crictl ps --name etcd -q) etcdctl \
  --endpoints=https://127.0.0.1:2379 \
  --cacert=$ETCD_CERT/server-ca.crt \
  --cert=$ETCD_CERT/server-client.crt \
  --key=$ETCD_CERT/server-client.key \
  member list
```

If one member shows `unstarted` or is missing:

**Recovery (3 steps):**

```bash
# Step 1: remove the broken member from a healthy node
MEMBER_ID=<id from member list>
crictl exec <etcd-container-id> etcdctl \
  --endpoints=https://127.0.0.1:2379 \
  --cacert=$ETCD_CERT/server-ca.crt \
  --cert=$ETCD_CERT/server-client.crt \
  --key=$ETCD_CERT/server-client.key \
  member remove $MEMBER_ID
```

```bash
# Step 2: on the broken node, wipe the etcd data and add a rejoin config
rodeo ssh harvester1   # or whichever node is broken
sudo rm -rf /var/lib/rancher/rke2/server/db/etcd
sudo tee /etc/rancher/rke2/config.yaml.d/00-rejoin.yaml <<EOF
server: https://192.168.122.10:9345
token: $(grep harvester_token ~/.rodeo/secrets.yaml | awk '{print $2}')
EOF
```

```bash
# Step 3: restart rke2-server on the broken node
sudo systemctl restart rke2-server
# Wait ~3 minutes, then verify:
kubectl get nodes   # all should be Ready
```

---

## libvirt not starting

**Symptom:** `virsh list` fails with a connection error.

**Confirm:**

```bash
systemctl status virtqemud.socket virtnetworkd.socket
```

SLES 16 uses **modular libvirt** (socket-activated daemons), not the monolithic `libvirtd`. If the sockets are inactive:

```bash
sudo systemctl enable --now virtqemud.socket virtnetworkd.socket virtstoraged.socket
```

---

## virbr0 missing after host reboot

**Symptom:** VMs cannot start because `virbr0` does not exist.

**Cause:** `libvirt-guests` was not enabled (the `finalise` phase was skipped or failed), so libvirt did not start automatically.

**Fix:**

```bash
sudo virsh net-start default
sudo virsh net-autostart default
```

Or re-run finalise:

```bash
rodeo deploy --from finalise --finalise
```

---

## Accidentally destroyed the virbr0 network with virsh

**Symptom:** ran `virsh net-destroy default` while the cluster was running. All VM network connectivity is lost.

**Fix (restore connectivity without VM restart):**

```bash
# Re-create the bridge and reattach tap devices
sudo ip link set virbr0 up
for tap in $(virsh domiflist harvester1 | awk '/vnet/{print $1}') \
           $(virsh domiflist harvester2 | awk '/vnet/{print $1}') \
           $(virsh domiflist harvester3 | awk '/vnet/{print $1}'); do
    sudo ip link set $tap master virbr0
    sudo ip link set $tap up
done
sudo ip neigh flush dev virbr0

# Restart the libvirt network (re-applies DNAT rules and firewall hook)
sudo virsh net-start default
sudo /etc/libvirt/hooks/network default started
```

Verify connectivity:

```bash
ping -c 3 192.168.122.11   # harvester1
ping -c 3 192.168.122.10   # VIP
```

If VMs lost their cluster state, you may need to recover etcd (see above).

---

## Full host reset

Use this when you want to start over completely, wipes all lab VMs, disks, state, and credentials, but leaves packages and the rodeo binary:

```bash
rodeo stop --all --yes 2>/dev/null || true   # graceful stop first
rodeo clean --all --yes --secrets --force-network
```

`rodeo clean` (with or without `--all`) removes only VMs that carry rodeo's mark, `rodeo:plan=<lab>` in the libvirt domain description, and lists each one with its lab before it asks. A VM without the mark is skipped with a line saying so, whatever its name. Labs deployed before rodeo marked its VMs need `--include-unmarked` once: on a lab clean it takes the plan's unmarked VMs too, and with `--all` it adds unmarked VMs with a rodeo-like name. If libvirt cannot be read, clean stops with an error and removes nothing.

Then deploy fresh:

```bash
rodeo up --profile <name>
```

---

## "This host already runs lab ..." (exit 75)

A bare-metal host runs one rodeo at a time. The first deploy records the lab, its owner, its co-owners and the deploy time in `/var/lib/rodeo/host-lab.yaml`. `rodeo status` shows it on the `Host` line. Cloud hosts keep no record.

The numbered copies that `rodeo instances new` makes (`smlm-workshop-1`, `smlm-workshop-2`) are one rodeo. They share the host, they may deploy at the same time, and `rodeo status` lists each one. Keep the name and the `instance:` number that the command wrote: a lab-in-a-box lab whose name does not end in its own number counts as a different lab. Each copy needs its own directory.

`rodeo deploy`, `rodeo up` and `rodeo clean` exit 75 and name the lab and its owner when:

- the host already runs a different lab
- a deploy or a clean of that lab, or of the same copy, is still running (the message gives its pid, and the log of a deploy)
- you are not the owner or a co-owner

No flag skips this.

**Set your owner name.** A bare-metal deploy needs one. Add it once to `~/.rodeo/config.yaml` on the host, as the user who runs rodeo:

```yaml
owner: you@example.com
```

`RODEO_OWNER` overrides the file, for example in CI. With `rodeo up --target remote`, the owner comes from the laptop: set it there, not on the KVM host. The KVM host is asked first, and if it is busy the command exits 75 before it sends anything. For a [fleet](fleet.md) on your own hosts, set `owner:` in `~/.rodeo/config.yaml` on each host, for the user the fleet logs in as.

**Let others redeploy or clean the lab.** List them in the plan. The list is saved when the owner deploys:

```yaml
lab:
  co_owners:
    - teammate@example.com
```

**Free the host.** The owner or a co-owner runs this in the lab's directory. With several copies, run it in each copy's directory (or `rodeo instances clean`); the last one frees the host:

```bash
rodeo clean
```

`rodeo clean --all` also frees it, for the same people, but not while any copy deploys or is cleaned. For a lab-in-a-box lab it removes only the copy in whose directory you run it. If other copies are left, the host stays taken, and clean prints each one with the directory to run `rodeo clean` in. A failed deploy keeps the host, because its VMs may still be there. If clean leaves any of the lab's VMs behind, it says so and the host stays taken: fix the cause and run it again. That includes a VM you took out of the plan after the deploy: put it back in the plan and clean again, or run `rodeo clean --all`, which removes every rodeo VM on the host. If a lab-in-a-box lab lost its `.labinabox/lab.json`, clean cannot remove its VMs: it names the ones it finds, and you remove them with `virsh` before you run clean again.

---

## Collect a support bundle

```bash
rodeo logs --bundle -o rodeo-bundle.tar.gz
```

The bundle includes: redacted plan (secrets replaced with `***`), phase state, recent serial log tails for all VMs, and `virsh` domain info. Attach it when filing a bug or escalating to maintainers.

---

## Multi-host workshop failures

For fleet deploys, pick the failing host from the job file or `rodeo fleet status`, then pull forensics to the laptop:

```bash
rodeo fleet diagnose -f workshop.yaml                  # failed hosts (default)
rodeo fleet diagnose -f workshop.yaml --all-selected   # every selected host
```

See [Fleet: Diagnose](fleet.md#diagnose-failure-forensics) for the artifact layout.

---

## "This machine cannot host labs" / "not a supported KVM host"

**Confirm:** `rodeo up` or `rodeo deploy` stops with `macOS cannot host labs` or `<distribution> is not a supported KVM host`.

**Why:** labs run on SLES 16 / Leap 16 only. Any other machine is a control machine: it drives hosts on AWS or over SSH but never runs a lab itself.

**Fix:** deploy to the cloud from that machine, or run rodeo on a SLES 16 host:

```bash
rodeo up --profile <name> --target aws
```

`RODEO_ALLOW_ANY_KVM_HOST=1` lets you try a local lab on another Linux anyway, unsupported.

---

## Install fails with `setuptools>=68` or another pip error

**Confirm:** `install.sh` stops while setting up the Python environment, often on SLES/Leap 15 (Python 3.6).

**Fix:** re-run the current installer. Since v0.22 it installs a control machine on those systems, with a Python 3.10+ it finds or a private one it downloads, and it rebuilds the broken environment:

```bash
curl -fsSL https://raw.githubusercontent.com/avaleror/rodeo-cli/main/install.sh | bash
```

---

## AWS: start a deploy and come back later

`rodeo up --target aws --detach` returns as soon as the host has started `rodeo up`. It prints one JSON line (`pid`, `log`, `host`) and the deploy keeps running on the host. Check on it from the lab directory:

```bash
rodeo status --cloud            # running / exited N / gone / none, plus the last 40 log lines
rodeo status --cloud --lines 200 --output json
```

`gone` means the recorded process is dead without an exit code (killed, or the host rebooted). A second `rodeo up --target aws` while one runs stops with exit 75. Without `--detach`, `rodeo up --target aws` waits and follows the log as before.

`--detach` works the same way for `gcp` and for `deployment_target: remote`. The files on the host are `gcp-up.log` or `remote-up.log`, with `.pid` and `.exit` beside them. `rodeo status --cloud` reads whichever this plan deploys to. A remote plan names the host. rodeo does not create it and does not destroy it.

The MCP server detaches `aws` only. A `gcp` or `remote` deploy started from `rodeo_up` blocks until the host finishes. `rodeo_status` with `cloud: true` can still read a detached run.

---

## AWS: login, region and capacity errors

| Message | Fix |
|---------|-----|
| `session has expired` / `CreateOAuth2Token` | Run `aws login` again. A transient `CreateOAuth2Token` error mid-command can also just need a re-run. |
| `MissingDependencyException` | The `[aws]` extra is missing (`boto3[crt]`). Re-run `install.sh`, which installs it on control machines. |
| `no default VPC in <region>` | That region has no default VPC. Export `RODEO_AWS_REGION` to one that has, or set `provider.region` and `provider.subnet_id` in the plan. |
| `not offered in region` / `not enough capacity` | Try another region or `--instance-tier`, or pin `provider.instance_type`. rodeo never downsizes on its own. |
| `has no public IP` / no internet route | The subnet does not route to an internet gateway. Pick a public subnet. |

---

## AWS: lab unreachable or host gone

**UI or SSH times out from your laptop.** rodeo's security group only admits the public IP you had when the host was created. If your IP changed (new network, VPN), re-run `rodeo up --target aws` from the lab directory: it moves the rule to your current IP and skips phases already done.

**The host disappeared during a session.** The dead-man switch terminated it: every cloud host expires `provider.ttl_hours` after launch (6 by default), shown as `Self-destructs` at the end of `rodeo up` and in the `rodeo-expires-at` instance tag. Re-deploy, and set a longer `provider.ttl_hours` before creating hosts for long sessions.

**Is anything still billing?** Tear down with `rodeo destroy --cloud --yes --config-dir <lab dir>` (or `rodeo fleet deprovision`, alias `rodeo fleet destroy`, for a fleet). Both also remove the local leftovers of the terminated hosts (host keys, student keys, `~/.rodeo/fleet/<name>/`), so a new instance that reuses an IP never trips a stale host key. To check every region for leftovers:

```bash
for r in $(aws ec2 describe-regions --query 'Regions[].RegionName' --output text); do
  aws ec2 describe-instances --region "$r" \
    --filters Name=tag:ManagedBy,Values=rodeo Name=instance-state-name,Values=pending,running,stopping,stopped \
    --query 'Reservations[].Instances[].[InstanceId,InstanceType,State.Name]' --output text
done
```

---

## `sudo rodeo` / `sudo ssh -i /root/.ssh/id_ed25519 ...` says "command not found"

SUSE's default `/usr/etc/sudoers` ships two conflicting `Defaults secure_path=`
lines; the second (narrower, missing `/usr/local/*`) wins, so `sudo` can't find
`rodeo` (installed under `/usr/local/bin`) even though it works fine without
`sudo`. The `kvm_host` phase fixes this automatically on SUSE hosts (see
`/etc/sudoers.d/rodeo-secure-path`) starting with a fresh `rodeo deploy`.

If you hit this on a host with VMs already running, don't re-run `--from
kvm_host` just for this: on a live lab that phase also re-touches firewalld
and the libvirt network, which can conflict with domains that are already up.
Apply the one-off fix directly instead:

```bash
echo 'Defaults secure_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"' \
  | sudo tee /etc/sudoers.d/rodeo-secure-path >/dev/null
sudo visudo -c   # confirm it parses before trusting it
```
