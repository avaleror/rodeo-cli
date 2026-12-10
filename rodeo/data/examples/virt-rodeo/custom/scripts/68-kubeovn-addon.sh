#!/bin/bash
# virt-rodeo: turn on Harvester's kubeovn-operator add-on.
#
# suse-virt-rodeo's chapter 5 (The Invisible Intruder) has the student create
# an OverlayNetwork VM network and a subnet under Networks > Virtual Private
# Cloud. Both need Kube-OVN, which Harvester ships as the kubeovn-operator
# add-on, disabled by default. The Instruqt image has it on already; a fresh
# rodeo cluster does not, and Harvester then rejects the network with
# "kubeovn is not yet enabled". Found in the AWS walk on 2026-12-10.
#
# Idempotent: an add-on that is already enabled is left alone. Never fails
# the deploy: a warning names the chapter that will break instead.

set -uo pipefail
export KUBECONFIG="${KUBECONFIG:-/root/.rodeo/harvester-kubeconfig}"

log(){ echo ">>> [kubeovn-addon] $*"; }

ADDON="kubeovn-operator"
ADDON_NS="kube-system"
WAIT_SECONDS="${KUBEOVN_WAIT_SECONDS:-300}"

if ! kubectl get addons.harvesterhci.io -n "${ADDON_NS}" "${ADDON}" &>/dev/null; then
  log "warn: add-on ${ADDON_NS}/${ADDON} not found; chapter 5's overlay network will not work."
  exit 0
fi

if [ "$(kubectl get addons.harvesterhci.io -n "${ADDON_NS}" "${ADDON}" -o jsonpath='{.spec.enabled}')" = "true" ]; then
  log "${ADDON} already enabled."
else
  log "enabling ${ADDON} ..."
  kubectl patch addons.harvesterhci.io -n "${ADDON_NS}" "${ADDON}" --type merge \
    -p '{"spec":{"enabled":true}}' >/dev/null \
    || { log "warn: could not enable ${ADDON}; chapter 5's overlay network will not work."; exit 0; }
fi

waited=0
while [ "${waited}" -lt "${WAIT_SECONDS}" ]; do
  status="$(kubectl get addons.harvesterhci.io -n "${ADDON_NS}" "${ADDON}" -o jsonpath='{.status.status}' 2>/dev/null)"
  if [ "${status}" = "AddonDeploySuccessful" ]; then
    log "${ADDON} deployed."
    exit 0
  fi
  sleep 10
  waited=$((waited + 10))
done
log "warn: ${ADDON} not deployed after ${WAIT_SECONDS}s (status '${status:-unknown}'); check it before chapter 5."
exit 0
