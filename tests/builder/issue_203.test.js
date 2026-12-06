// Issue #203 (page side): only the deployment targets this host can use are offered,
// and the ones held back for lack of credentials are named for an "Add credentials" link.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const RB = require(path.join(process.cwd(), "rodeo", "builder", "htdocs", "logic.js"));

const targets = ["aws", "baremetal", "gcp", "instruqt", "remote"];
const none = { available: true, items: [] };
const ready = { aws: false, gcp: true, instruqt: false };

test("targets that are not ready are not offered", () => {
  assert.deepEqual(RB.targetChoices(targets, "baremetal", none, ready), ["baremetal", "gcp"]);
});

test("the rodeo's own target stays, ready or not", () => {
  assert.deepEqual(RB.targetChoices(targets, "aws", none, ready), ["aws", "baremetal", "gcp"]);
});

test("a target the server says nothing about stays (plugins)", () => {
  assert.deepEqual(RB.targetChoices([...targets, "vultr"], "baremetal", none, ready),
    ["baremetal", "gcp", "vultr"]);
});

test("without readiness from the server nothing changes (static page, old server)", () => {
  assert.deepEqual(RB.targetChoices(targets, "baremetal", none), ["aws", "baremetal", "gcp", "instruqt"]);
});

test("the held-back targets are named for the Add credentials link", () => {
  assert.deepEqual(RB.targetsNeedingCredentials(targets, "baremetal", none, ready), ["aws", "instruqt", "remote"]);
  assert.deepEqual(RB.targetsNeedingCredentials(targets, "aws", none, ready), ["instruqt", "remote"]);
  const host = { available: true, items: [{ id: "2", type: "kvm-host", name: "kvm-01" }] };
  const allReady = { aws: true, gcp: true, instruqt: true };
  assert.deepEqual(RB.targetsNeedingCredentials(targets, "baremetal", host, allReady), []);
});
