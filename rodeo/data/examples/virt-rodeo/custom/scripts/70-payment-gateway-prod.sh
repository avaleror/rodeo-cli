#!/bin/bash
# virt-rodeo copy of virt-workshop's 70-webserver-prod.sh, shaped like the
# Instruqt image the suse-virt-rodeo track was written against: chapter 4
# live-migrates `webserver-prod` and SSHes to it as `sles` at the
# hard-coded 192.168.122.147 (its setup sets PAYMENT_GATEWAY_IP to that).
# The track settled on the name webserver-prod in July 2026 (chapters 4, 5
# and 6 and track_scripts all use it), so here the VM is named
# webserver-prod (the file keeps its old name), gets a fixed MAC plus a
# libvirt DHCP reservation for .147 (a reservation, so the DHCP pool never
# hands .147 to another VM), and cloud-init adds a `sles` user holding the
# same keys. virt-workshop's own script is unchanged.
# suse-virt-workshop custom_scripts step 4/4.
#
# Pre-creates the two VMs suse-virt-rodeo's chapter 4 (The Rising Tide,
# zero-downtime live migration) assumes exist before the student arrives:
#   webserver-prod          the payment gateway that gets live-migrated
#   daily-batch-processor   the non-critical VM that gets paused/unpaused,
#                           first scheduled onto webserver-prod's own node so
#                           the two VMs are guaranteed to collide on arrival
#                           (matches suse-virt-rodeo's
#                           04-the-rising-tide-live-migration/setup-kvm-host,
#                           which pins it there for exactly this reason,
#                           then releases the pin once placed)
# On the Instruqt track these are baked into the saved cluster image; a
# from-scratch `rodeo up` deploy starts from a genuinely blank cluster, so
# this script builds the same end state on top of the plain harvester+rancher
# deploy: namespace, VM network, node labels, and both VMs — bringing
# Exercise 4.1 to parity with the Instruqt track instead of asking the
# student to build it by hand.
#
# Runs after 50-image-cache.sh (needs the cached image already served),
# 60-nfs-backup-target.sh (order only) and 65-student-kit.sh (the lab VM key)
# as the last of the four custom_scripts. Idempotent: every kubectl step checks before
# creating (this is a no_cache_phase, so it reruns on every `rodeo up`).
#
# KNOWN RISK: the NetworkAttachmentDefinition shape below (bridge on mgmt-br,
# vlan 0 = untagged/native, piggybacking the same L2 as harvester1-3
# themselves) follows Harvester's standard "VM Network on the management
# network" convention, but suse-virt-rodeo's own repo has this baked into
# its image rather than scripted anywhere — there is no proven-working
# manifest to copy. Live-verified working on rodeo-cli's virt-workshop
# profile (same shape, AWS-hosted) 2026-09-12; re-verify VM connectivity
# after a fresh deploy on your own KVM host too, since the bridge name
# (`mgmt-br`) depends on how libvirt named it during `vms`/`cluster`.

set -uo pipefail
# rodeo up writes ~/.rodeo for the invoking user: /root on a single host, the
# SSH user's home (ec2-user) on a fleet host. rodeo sets KUBECONFIG when it runs
# this script; a hand run (e.g. `fleet lab-images --run`) finds it here.
if [ -z "${KUBECONFIG:-}" ]; then
  for _h in "$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)" /root; do
    if [ -n "$_h" ] && [ -s "$_h/.rodeo/harvester-kubeconfig" ]; then
      KUBECONFIG="$_h/.rodeo/harvester-kubeconfig"; break
    fi
  done
fi
export KUBECONFIG="${KUBECONFIG:-/root/.rodeo/harvester-kubeconfig}"

log(){ echo ">>> [webserver-prod] $*"; }

NS="prod"
NET_NAME="service"
NET="${NS}/${NET_NAME}"
IMAGE_NS="official-images"
IMAGE_HTTP_URL="http://192.168.122.1:8889/Leap-16.0-Minimal-VM.x86_64-Cloud.qcow2"
IMAGE_DISPLAY_NAME="Leap-16.0-Minimal-VM.x86_64-Cloud.qcow2"
VM_NAME="webserver-prod"
GATEWAY_MAC="52:54:00:12:01:47"
GATEWAY_IP="192.168.122.147"

for pubkey_file in /root/.rodeo/ssh/id_ed25519.pub /root/.ssh/id_ed25519.pub /root/.ssh/id_rsa.pub; do
  [ -f "${pubkey_file}" ] && SSH_PUBKEY="$(cat "${pubkey_file}")" && break
done
if [ -z "${SSH_PUBKEY:-}" ]; then
  log "warn: no SSH public key found in any known location; ${VM_NAME} will come up without SSH access."
  SSH_PUBKEY=""
fi
# The shared lab VM key from 65-student-kit.sh, so users without root (a
# claim-portal student) can SSH to these VMs too (Exercise 4.4).
LAB_VM_PUBKEY=""
[ -f /opt/suse-virt-workshop/lab-vm-key.pub ] && LAB_VM_PUBKEY="$(cat /opt/suse-virt-workshop/lab-vm-key.pub)"
# cloud-init list items, indented for the userData block below.
AUTHORIZED_KEYS=""
for k in "${SSH_PUBKEY}" "${LAB_VM_PUBKEY}"; do
  [ -n "${k}" ] && AUTHORIZED_KEYS+="${AUTHORIZED_KEYS:+$'\n'}              - ${k}"
done

# The same keys again for the `sles` user (deeper indent: inside users:).
SLES_KEYS=""
for k in "${SSH_PUBKEY}" "${LAB_VM_PUBKEY}"; do
  [ -n "${k}" ] && SLES_KEYS+="${SLES_KEYS:+$'\n'}                  - ${k}"
done

# DHCP reservation for the payment gateway, on the libvirt network the VM
# bridges onto. Idempotent: added once, live and persistent.
if ! virsh net-dumpxml default 2>/dev/null | grep -q "mac='${GATEWAY_MAC}'"; then
  log "reserving ${GATEWAY_IP} for ${VM_NAME} (${GATEWAY_MAC}) in libvirt DHCP ..."
  virsh net-update default add ip-dhcp-host \
    "<host mac='${GATEWAY_MAC}' name='${VM_NAME}' ip='${GATEWAY_IP}'/>" --live --config \
    || log "warn: could not add the DHCP reservation; ${VM_NAME} will get a random address."
fi

log "waiting for kubeconfig / API server ..."
for _ in $(seq 1 30); do
  kubectl get nodes &>/dev/null && break
  sleep 5
done
kubectl get nodes &>/dev/null || { echo ">>> [webserver-prod] FAILED: API server not reachable" >&2; exit 1; }

# --- Namespace ---------------------------------------------------------
log "ensuring namespace ${NS} ..."
kubectl create namespace "${NS}" --dry-run=client -o yaml | kubectl apply -f - >/dev/null

# --- Node labels (stage=prod/dev, matching suse-virt-rodeo's exactly one
# non-candidate-node story for chapter 4's live migration) ---------------
log "labeling nodes (harvester1/2 = stage=prod, harvester3 = stage=dev) ..."
for NODE in harvester1 harvester2; do
  kubectl label node "${NODE}" stage=prod migration=yes \
    network.harvesterhci.io/service=true storage=prod --overwrite >/dev/null \
    || log "warn: failed to label ${NODE}"
done
kubectl label node harvester3 stage=dev storage=dev --overwrite >/dev/null \
  || log "warn: failed to label harvester3"

# --- VM network (NetworkAttachmentDefinition) ---------------------------
log "ensuring VM network ${NET} ..."
if ! kubectl get network-attachment-definitions.k8s.cni.cncf.io -n "${NS}" "${NET_NAME}" &>/dev/null; then
  cat <<EOF | kubectl apply -f -
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
  name: ${NET_NAME}
  namespace: ${NS}
  annotations:
    network.harvesterhci.io/vlan-id: "0"
    network.harvesterhci.io/route: '{"mode":"auto"}'
spec:
  config: '{"cniVersion":"0.3.1","name":"${NET_NAME}","type":"bridge","bridge":"mgmt-br","promiscMode":true,"vlan":0,"ipam":{}}'
EOF
fi

log "waiting for VM network ${NET} to be reconciled ..."
for _ in $(seq 1 24); do
  kubectl get network-attachment-definitions.k8s.cni.cncf.io -n "${NS}" "${NET_NAME}" &>/dev/null && break
  sleep 5
done

# --- SSH KeyPair prod/default -------------------------------------------
# The track's chapter 3 picks SSHKey prod/default for the-engine-01 and its
# check wants it in the VM's sshNames; chapter 3's solve reads its public
# key. The Instruqt image has it baked in, a from-scratch deploy has none,
# so the UI offers only "Create a New...". It holds the shared lab VM key
# (the student's default key), so the student can SSH to the VMs built with
# it. Created only when missing: an existing KeyPair is never changed.
KEYPAIR_PUBKEY="${LAB_VM_PUBKEY:-${SSH_PUBKEY}}"
if kubectl get keypairs.harvesterhci.io -n "${NS}" default &>/dev/null; then
  log "KeyPair ${NS}/default already exists, leaving it as it is."
elif [ -z "${KEYPAIR_PUBKEY}" ]; then
  log "warn: no public key for KeyPair ${NS}/default; chapter 3 needs it."
else
  log "creating KeyPair ${NS}/default ..."
  cat <<EOF | kubectl create -f - >/dev/null || log "warn: could not create KeyPair ${NS}/default."
apiVersion: harvesterhci.io/v1beta1
kind: KeyPair
metadata:
  name: default
  namespace: ${NS}
spec:
  publicKey: ${KEYPAIR_PUBKEY}
EOF
fi

# --- VM image (VirtualMachineImage, downloaded from the local cache) ----
find_image() {
  kubectl get virtualmachineimages.harvesterhci.io -n "${IMAGE_NS}" \
    -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.spec.url}{"\n"}{end}' 2>/dev/null \
    | grep -F "${IMAGE_HTTP_URL}" | awk '{print $1}' | head -n1
}

log "ensuring namespace ${IMAGE_NS} ..."
kubectl create namespace "${IMAGE_NS}" --dry-run=client -o yaml | kubectl apply -f - >/dev/null

log "checking for cached image in ${IMAGE_NS} ..."
IMAGE_NAME="$(find_image)"
if [ -z "${IMAGE_NAME}" ]; then
  log "not found — creating VirtualMachineImage from ${IMAGE_HTTP_URL} ..."
  cat <<EOF | kubectl create -f -
apiVersion: harvesterhci.io/v1beta1
kind: VirtualMachineImage
metadata:
  generateName: image-
  namespace: ${IMAGE_NS}
spec:
  sourceType: download
  displayName: ${IMAGE_DISPLAY_NAME}
  url: ${IMAGE_HTTP_URL}
  storageClassParameters:
    numberOfReplicas: "1"
EOF
  sleep 5
  IMAGE_NAME="$(find_image)"
fi

log "waiting for image ${IMAGE_NS}/${IMAGE_NAME:-<pending>} to become Active (up to 10 minutes) ..."
READY=""
for _ in $(seq 1 60); do
  [ -z "${IMAGE_NAME}" ] && IMAGE_NAME="$(find_image)"
  if [ -n "${IMAGE_NAME}" ]; then
    READY="$(kubectl get virtualmachineimages.harvesterhci.io -n "${IMAGE_NS}" "${IMAGE_NAME}" \
      -o jsonpath='{.status.progress}' 2>/dev/null)"
    [ "${READY}" = "100" ] && break
  fi
  sleep 10
done

if [ -z "${IMAGE_NAME}" ] || [ "${READY:-}" != "100" ]; then
  echo ">>> [webserver-prod] FAILED: image not Active after 10 minutes — skipping VM creation" >&2
  exit 1
fi
log "image ready: ${IMAGE_NS}/${IMAGE_NAME}"

IMAGE_SC="$(kubectl get virtualmachineimages.harvesterhci.io -n "${IMAGE_NS}" "${IMAGE_NAME}" \
  -o jsonpath='{.status.storageClassName}' 2>/dev/null)"
[ -n "${IMAGE_SC}" ] || { echo ">>> [webserver-prod] FAILED: no storageClassName on ${IMAGE_NS}/${IMAGE_NAME}" >&2; exit 1; }

# The boot disk PVC must be >= the image's own virtual (logical) size, not its
# download size — a qcow2's compressed download can be tiny while its
# filesystem is much larger. Compute the real floor from .status.virtualSize
# instead of hardcoding a value that only happens to work for today's cached
# image. (Live-caught on rodeo-cli's virt-workshop profile 2026-09-12
# with a hardcoded 5Gi — see that repo's git history for the failure mode
# this avoids. Also why this script never hardcodes a *display* size in its
# own comments beyond the DISK_GI floor below: the cached image has changed
# more than once — currently Leap-16.0-Minimal-VM.x86_64-Cloud.qcow2, ~322
# MiB download / ~1.42 GiB virtual size, comfortably under the 5Gi floor;
# openSUSE Leap Micro, used 2026-09-18 through 2026-09-23, reported a fixed
# ~32 GiB virtual size regardless of its own ~1.5 GiB download and forced
# DISK_GI well past this floor on every VM — see 50-image-cache.sh's header
# for why that image was dropped.)
IMAGE_VIRTUAL_SIZE="$(kubectl get virtualmachineimages.harvesterhci.io -n "${IMAGE_NS}" "${IMAGE_NAME}" \
  -o jsonpath='{.status.virtualSize}' 2>/dev/null)"
GIB=1073741824
DISK_GI=5
if [ -n "${IMAGE_VIRTUAL_SIZE}" ] && [ "${IMAGE_VIRTUAL_SIZE}" -gt 0 ] 2>/dev/null; then
  # Ceiling-divide to whole GiB, then add a 1 GiB buffer.
  NEEDED_GI=$(( (IMAGE_VIRTUAL_SIZE + GIB - 1) / GIB + 1 ))
  [ "${NEEDED_GI}" -gt "${DISK_GI}" ] && DISK_GI="${NEEDED_GI}"
else
  log "warn: could not read image virtualSize, falling back to ${DISK_GI}Gi (may be too small)"
fi
log "boot disk size: ${DISK_GI}Gi (image virtualSize=${IMAGE_VIRTUAL_SIZE:-unknown} bytes)"

# --- VM creation (shared by webserver-prod and daily-batch-processor) -----
# 1 vCPU / 1 GiB RAM each — matches this workshop's own documented spec for
# the student-created version of these VMs (old Exercise 4.1); the boot disk
# is sized dynamically above from the cached image's real virtual size.
# ``pin_node``, when set, forces initial scheduling onto that exact node
# (kubernetes.io/hostname) instead of the normal stage=prod pool — used only
# for daily-batch-processor's guaranteed first collision with webserver-prod.
create_vm() {
  local name="$1" pin_node="${2:-}" mac="${3:-}"
  # Quoted: unquoted, YAML 1.1 reads 52:54:00:12:01:47 as a base-60 number.
  local mac_line=""
  [ -n "${mac}" ] && mac_line=$'\n            macAddress: "'"${mac}"'"'
  local affinity_key affinity_value

  if kubectl get vm -n "${NS}" "${name}" &>/dev/null; then
    log "${name} already exists, skipping creation."
    return
  fi

  if [ -n "${pin_node}" ]; then
    log "creating ${name} (1 vCPU / 1 GiB / ${DISK_GI}Gi, DHCP on ${NET}), pinned to node ${pin_node} for a guaranteed first collision with webserver-prod ..."
    affinity_key="kubernetes.io/hostname"
    affinity_value="${pin_node}"
  else
    log "creating ${name} (1 vCPU / 1 GiB / ${DISK_GI}Gi, DHCP on ${NET}) ..."
    affinity_key="stage"
    affinity_value="prod"
  fi

  cat <<EOF | kubectl apply -f -
apiVersion: kubevirt.io/v1
kind: VirtualMachine
metadata:
  name: ${name}
  namespace: ${NS}
  labels:
    stage: prod
  annotations:
    harvesterhci.io/volumeClaimTemplates: |-
      [{"metadata":{"name":"${name}-disk-0","annotations":{"harvesterhci.io/imageId":"${IMAGE_NS}/${IMAGE_NAME}"}},"spec":{"accessModes":["ReadWriteMany"],"resources":{"requests":{"storage":"${DISK_GI}Gi"}},"volumeMode":"Block","storageClassName":"${IMAGE_SC}"}}]
spec:
  runStrategy: Always
  template:
    metadata:
      labels:
        harvesterhci.io/vmName: ${name}
    spec:
      hostname: ${name}
      evictionStrategy: LiveMigrateIfPossible
      affinity:
        nodeAffinity:
          requiredDuringSchedulingIgnoredDuringExecution:
            nodeSelectorTerms:
            - matchExpressions:
              - key: ${affinity_key}
                operator: In
                values:
                - ${affinity_value}
      domain:
        cpu:
          cores: 1
          sockets: 1
          threads: 1
        resources:
          requests:
            cpu: "1"
            memory: 1Gi
          limits:
            cpu: "1"
            memory: 1Gi
        machine:
          type: q35
        devices:
          disks:
          - name: disk-0
            bootOrder: 1
            disk:
              bus: virtio
          - name: cloudinitdisk
            disk:
              bus: virtio
          interfaces:
          - name: default
            model: virtio
            bridge: {}${mac_line}
      networks:
      - name: default
        multus:
          networkName: ${NET}
      volumes:
      - name: disk-0
        persistentVolumeClaim:
          claimName: ${name}-disk-0
      - name: cloudinitdisk
        cloudInitNoCloud:
          userData: |
            #cloud-config
            hostname: ${name}
            ssh_authorized_keys:
${AUTHORIZED_KEYS}
            users:
              - default
              - name: sles
                shell: /bin/bash
                sudo: ALL=(ALL) NOPASSWD:ALL
                ssh_authorized_keys:
${SLES_KEYS}
EOF
}

wait_running() {
  local name="$1" phase=""
  log "waiting for ${name} to reach Running phase (up to 5 minutes) ..."
  for _ in $(seq 1 30); do
    phase="$(kubectl get vmi -n "${NS}" "${name}" -o jsonpath='{.status.phase}' 2>/dev/null)"
    [ "${phase}" = "Running" ] && { log "${name}: Running"; return; }
    sleep 10
  done
  log "warn: ${name} not Running yet after 5 minutes (non-fatal, check the UI)."
}

create_vm "${VM_NAME}" "" "${GATEWAY_MAC}"
wait_running "${VM_NAME}"

# --- daily-batch-processor: the "pause target" chapter 4 also needs --------
# Resolve webserver-prod's current node so the first placement is guaranteed
# to collide with it — otherwise the scheduler might just as easily pick the
# other stage=prod node, making the story's contention a coin flip. Bounded
# to 2 minutes; if it doesn't resolve, the VM still schedules fine, just
# without the guaranteed collision (non-fatal).
BATCH_VM_NAME="daily-batch-processor"
if ! kubectl get vm -n "${NS}" "${BATCH_VM_NAME}" &>/dev/null; then
  log "resolving ${VM_NAME}'s current node for ${BATCH_VM_NAME}'s initial placement ..."
  WEBSERVER_NODE=""
  for _ in $(seq 1 12); do
    WEBSERVER_NODE="$(kubectl get vmi -n "${NS}" "${VM_NAME}" -o jsonpath='{.status.nodeName}' 2>/dev/null)"
    [ -n "${WEBSERVER_NODE}" ] && break
    sleep 10
  done
  [ -n "${WEBSERVER_NODE}" ] && log "${VM_NAME} is on node ${WEBSERVER_NODE}." \
    || log "warn: could not resolve ${VM_NAME}'s node after 2 minutes; ${BATCH_VM_NAME} will schedule normally (stage=prod, may or may not collide)."
  create_vm "${BATCH_VM_NAME}" "${WEBSERVER_NODE}"
  wait_running "${BATCH_VM_NAME}"

  # Release the node pin now that placement has happened once — restores the
  # normal stage=prod affinity every other prod VM uses, so a future
  # reschedule isn't forced back onto webserver-prod's node forever. This
  # only affects scheduling decisions, so it never moves the VM that's
  # already running.
  log "releasing ${BATCH_VM_NAME}'s node pin (back to normal stage=prod scheduling) ..."
  kubectl patch vm -n "${NS}" "${BATCH_VM_NAME}" --type merge \
    -p '{"spec":{"template":{"spec":{"affinity":{"nodeAffinity":{"requiredDuringSchedulingIgnoredDuringExecution":{"nodeSelectorTerms":[{"matchExpressions":[{"key":"stage","operator":"In","values":["prod"]}]}]}}}}}}}' \
    || log "warn: failed to release ${BATCH_VM_NAME}'s node pin."
else
  log "${BATCH_VM_NAME} already exists, skipping creation."
fi

echo ">>> [webserver-prod] custom_scripts step complete."
exit 0
