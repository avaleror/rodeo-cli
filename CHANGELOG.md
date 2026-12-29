# Changelog

## [0.52.0](https://github.com/avaleror/rodeo-cli/compare/v0.51.0...v0.52.0) (2026-12-29)


### Features

* **agent:** ship rodeo-cli as a Claude Code plugin ([54a99e8](https://github.com/avaleror/rodeo-cli/commit/54a99e8dfdf862a5598d1cd358d561b7886d9a67))
* **agent:** ship rodeo-cli as a Claude Code plugin ([60e9043](https://github.com/avaleror/rodeo-cli/commit/60e90436dd224f06f5e31293a86de01739dd7969))
* **profiles:** read each bundled lab's label, RAM need and cloud sizes from its folder ([#484](https://github.com/avaleror/rodeo-cli/issues/484)) ([#500](https://github.com/avaleror/rodeo-cli/issues/500)) ([4526101](https://github.com/avaleror/rodeo-cli/commit/452610162fee60ff2357482fee969199ac104a7c))


### Bug Fixes

* **clean:** remove only VMs that carry rodeo's mark ([#474](https://github.com/avaleror/rodeo-cli/issues/474)) ([#496](https://github.com/avaleror/rodeo-cli/issues/496)) ([87ac58b](https://github.com/avaleror/rodeo-cli/commit/87ac58b731b63b866880889f3d519291148711a4))
* **cli:** build profile and target help from the registries ([#486](https://github.com/avaleror/rodeo-cli/issues/486)) ([#491](https://github.com/avaleror/rodeo-cli/issues/491)) ([c9d0f8c](https://github.com/avaleror/rodeo-cli/commit/c9d0f8ccfea32fb08fce3c889c7ee66082845352))
* **config:** treat a host-wide secrets path the user may not inspect as absent ([#477](https://github.com/avaleror/rodeo-cli/issues/477)) ([#489](https://github.com/avaleror/rodeo-cli/issues/489)) ([2e5b5e3](https://github.com/avaleror/rodeo-cli/commit/2e5b5e3fff498f40e144dd284451fc9f9c01323c))
* **deploy:** one rodeo per bare-metal host, with owner and co-owners ([#476](https://github.com/avaleror/rodeo-cli/issues/476)) ([#502](https://github.com/avaleror/rodeo-cli/issues/502)) ([e8cdbcf](https://github.com/avaleror/rodeo-cli/commit/e8cdbcfcc319fb71f233969a00c962cfadd715c5))
* **lab-in-a-box:** give each lab its own lab.json name ([197a760](https://github.com/avaleror/rodeo-cli/commit/197a760213eeb5d7e1edfa1c3605fb3a9b42b43e))
* **lab-in-a-box:** give each lab its own lab.json name ([c940abf](https://github.com/avaleror/rodeo-cli/commit/c940abf81d13f13e85b918cc0fb638920bf4a4fd))
* **plan:** list only the artifacts and the network the lab's profile uses ([#478](https://github.com/avaleror/rodeo-cli/issues/478)) ([#498](https://github.com/avaleror/rodeo-cli/issues/498)) ([1ad44b1](https://github.com/avaleror/rodeo-cli/commit/1ad44b13d22ed355c1b1340cef67351cb8b5c4c6))
* **plan:** say that deploy will not recreate a missing VM on the ansible provisioner ([#479](https://github.com/avaleror/rodeo-cli/issues/479)) ([#499](https://github.com/avaleror/rodeo-cli/issues/499)) ([4d2dda6](https://github.com/avaleror/rodeo-cli/commit/4d2dda69b234caf30797efa9865bc50fca9d9b33))
* **plan:** show phases that run every time apart from pending ones ([#480](https://github.com/avaleror/rodeo-cli/issues/480)) ([#501](https://github.com/avaleror/rodeo-cli/issues/501)) ([554d8c0](https://github.com/avaleror/rodeo-cli/commit/554d8c0047b72cb43bb4efc114735a69dae31762))
* **state:** write the lab state file whole or not at all ([#475](https://github.com/avaleror/rodeo-cli/issues/475)) ([#494](https://github.com/avaleror/rodeo-cli/issues/494)) ([c686fcf](https://github.com/avaleror/rodeo-cli/commit/c686fcf6b68893dc997c0197fa9fc38895ab6028))


### Documentation

* bring ROADMAP, CONTEXT and README up to v0.51 ([#487](https://github.com/avaleror/rodeo-cli/issues/487)) ([#492](https://github.com/avaleror/rodeo-cli/issues/492)) ([0c94726](https://github.com/avaleror/rodeo-cli/commit/0c94726e3b09300f9e1fc1f16163da7702585857))
* **custom-rodeos:** name the bundled plans that do not use lever ([#495](https://github.com/avaleror/rodeo-cli/issues/495)) ([#497](https://github.com/avaleror/rodeo-cli/issues/497)) ([8f49309](https://github.com/avaleror/rodeo-cli/commit/8f493092d3b84b6adb7b114586f9d29cad60c694))

## [0.51.0](https://github.com/avaleror/rodeo-cli/compare/v0.50.1...v0.51.0) (2026-12-19)


### Features

* **plan:** show manifests added, changed or removed in plan --diff ([#461](https://github.com/avaleror/rodeo-cli/issues/461)) ([#466](https://github.com/avaleror/rodeo-cli/issues/466)) ([7f8a167](https://github.com/avaleror/rodeo-cli/commit/7f8a1677a34f475f41ce23de3610326b6d8168d4))


### Bug Fixes

* **apply:** delete the objects of manifests removed from the lab ([#460](https://github.com/avaleror/rodeo-cli/issues/460)) ([#464](https://github.com/avaleror/rodeo-cli/issues/464)) ([0aacd71](https://github.com/avaleror/rodeo-cli/commit/0aacd71e41051e43a2f5400a1f53fdf0665e5886))
* **deploy:** re-run the downstream phase when downstream_clusters changes ([#467](https://github.com/avaleror/rodeo-cli/issues/467)) ([#468](https://github.com/avaleror/rodeo-cli/issues/468)) ([c02dc98](https://github.com/avaleror/rodeo-cli/commit/c02dc984ebc8b11fa833cc5429681825e4909a0b))
* **downstream:** re-register a node whose agent belongs to another cluster ([#452](https://github.com/avaleror/rodeo-cli/issues/452)) ([#465](https://github.com/avaleror/rodeo-cli/issues/465)) ([465c8e5](https://github.com/avaleror/rodeo-cli/commit/465c8e505bd0cec2ae8d5e3d2515270f12f7fc3c))
* **downstream:** reset a node Rancher released before it joins its new cluster ([#471](https://github.com/avaleror/rodeo-cli/issues/471)) ([#472](https://github.com/avaleror/rodeo-cli/issues/472)) ([34e847c](https://github.com/avaleror/rodeo-cli/commit/34e847ce090345e533a2d08c8ee2186d52fec4e9))
* **downstream:** wait for Rancher to release a moving node before resetting it ([#469](https://github.com/avaleror/rodeo-cli/issues/469)) ([#470](https://github.com/avaleror/rodeo-cli/issues/470)) ([a0037e6](https://github.com/avaleror/rodeo-cli/commit/a0037e63099fbd4b9de0fa58148da6627211fa56))
* **up:** guess a lab's profile from the recorded profile or a leading name match ([#455](https://github.com/avaleror/rodeo-cli/issues/455)) ([#458](https://github.com/avaleror/rodeo-cli/issues/458)) ([1944fc3](https://github.com/avaleror/rodeo-cli/commit/1944fc3221e836f04791af3db937340717109ff9))
* **up:** keep --name for the plan when --dir is given ([#456](https://github.com/avaleror/rodeo-cli/issues/456)) ([#463](https://github.com/avaleror/rodeo-cli/issues/463)) ([53b2803](https://github.com/avaleror/rodeo-cli/commit/53b28038e5575c7df7f193d71966b77f2a57b625))


### Documentation

* **cli:** point --config-dir help to node folders, not manifests/ ([#457](https://github.com/avaleror/rodeo-cli/issues/457)) ([#459](https://github.com/avaleror/rodeo-cli/issues/459)) ([24a2aaa](https://github.com/avaleror/rodeo-cli/commit/24a2aaa4a3d96bd341b589f753b1786efbb37c40))

## [0.50.1](https://github.com/avaleror/rodeo-cli/compare/v0.50.0...v0.50.1) (2026-12-19)


### Bug Fixes

* **apply:** find kubectl on K3s nodes and fail the phase on a failed manifest ([#453](https://github.com/avaleror/rodeo-cli/issues/453)) ([#454](https://github.com/avaleror/rodeo-cli/issues/454)) ([4dd0f56](https://github.com/avaleror/rodeo-cli/commit/4dd0f56482096b3be1373428636b802ae0186d78))
* **config:** a definition's harvester_node_names wins over the name heuristic ([#444](https://github.com/avaleror/rodeo-cli/issues/444)) ([#448](https://github.com/avaleror/rodeo-cli/issues/448)) ([7d775fa](https://github.com/avaleror/rodeo-cli/commit/7d775fac32a8f9c9844e1668b98456e31b32a41f))
* **deploy:** follow lever's plan to reconcile added, removed and changed VMs ([#446](https://github.com/avaleror/rodeo-cli/issues/446)) ([#449](https://github.com/avaleror/rodeo-cli/issues/449)) ([0f52335](https://github.com/avaleror/rodeo-cli/commit/0f523357440f340f430b33407cbc2326a5a94270))
* **downstream:** prune clusters and machines that left the definition ([#450](https://github.com/avaleror/rodeo-cli/issues/450)) ([#451](https://github.com/avaleror/rodeo-cli/issues/451)) ([12c1d6c](https://github.com/avaleror/rodeo-cli/commit/12c1d6c2252134d62ad0bf9471a801913741871d))
* **self-update:** reinstall with the [lever] extra ([#443](https://github.com/avaleror/rodeo-cli/issues/443)) ([#445](https://github.com/avaleror/rodeo-cli/issues/445)) ([145353b](https://github.com/avaleror/rodeo-cli/commit/145353b293d7b9dc08f627563b2900821a396c2e))

## [0.50.0](https://github.com/avaleror/rodeo-cli/compare/v0.49.0...v0.50.0) (2026-12-18)


### Features

* **plan:** --diff shows one row per VM and network with + ~ - ! ([#440](https://github.com/avaleror/rodeo-cli/issues/440)) ([65c9cba](https://github.com/avaleror/rodeo-cli/commit/65c9cba674b673bc382b516bcf132093861fe697))
* **registration:** register lab VMs and other guests over SSH ([#417](https://github.com/avaleror/rodeo-cli/issues/417)) ([#437](https://github.com/avaleror/rodeo-cli/issues/437)) ([b582157](https://github.com/avaleror/rodeo-cli/commit/b582157c3eda1600de79654a5aa5f008a8c3a90e))
* rodeo protect / unprotect against an accidental destroy ([#442](https://github.com/avaleror/rodeo-cli/issues/442)) ([3225c3a](https://github.com/avaleror/rodeo-cli/commit/3225c3a772155c6f15c1593e415c687e61806b14))

## [0.49.0](https://github.com/avaleror/rodeo-cli/compare/v0.48.0...v0.49.0) (2026-12-17)


### Features

* **registration:** regcode per architecture and documented safe sources ([#417](https://github.com/avaleror/rodeo-cli/issues/417)) ([#432](https://github.com/avaleror/rodeo-cli/issues/432)) ([4fbf5b7](https://github.com/avaleror/rodeo-cli/commit/4fbf5b70c80939308c234e43c80cd21e6cfad7b6))


### Bug Fixes

* **telco:** point sushy-tools at lever's pool on lever labs ([#435](https://github.com/avaleror/rodeo-cli/issues/435)) ([b9b9f12](https://github.com/avaleror/rodeo-cli/commit/b9b9f129f8f73ac208cf71e9889c25563285fa3a))

## [0.48.0](https://github.com/avaleror/rodeo-cli/compare/v0.47.0...v0.48.0) (2026-12-16)


### Features

* **cost:** add EBS volume size and public IPv4 to the AWS cost estimate ([#423](https://github.com/avaleror/rodeo-cli/issues/423)) ([#424](https://github.com/avaleror/rodeo-cli/issues/424)) ([0c22e16](https://github.com/avaleror/rodeo-cli/commit/0c22e16abbf5562dcaa871871e207a8263614910))
* **lever:** bundled suse-edge and suse-telco plans on lever ([#426](https://github.com/avaleror/rodeo-cli/issues/426)) ([1e3a780](https://github.com/avaleror/rodeo-cli/commit/1e3a7804965cef9105b43f8b498f3c43a3c819f3))
* **registration:** BYOS image on AWS and deregister on cloud destroy ([#417](https://github.com/avaleror/rodeo-cli/issues/417)) ([#427](https://github.com/avaleror/rodeo-cli/issues/427)) ([80c639f](https://github.com/avaleror/rodeo-cli/commit/80c639f6fba68b092b0ebff177ddbb6d64bacab8))
* **registration:** parse the registration block and register with suseconnect ([#417](https://github.com/avaleror/rodeo-cli/issues/417)) ([#420](https://github.com/avaleror/rodeo-cli/issues/420)) ([006af4d](https://github.com/avaleror/rodeo-cli/commit/006af4d561e64e1fe246bba53566e699ad66ae21))
* **registration:** register the host in rodeo up, rodeo registration command ([#417](https://github.com/avaleror/rodeo-cli/issues/417)) ([#425](https://github.com/avaleror/rodeo-cli/issues/425)) ([983ab91](https://github.com/avaleror/rodeo-cli/commit/983ab91c3a381769dba98f0aa3f3e6e3ce60cb71))
* **registration:** support transactional hosts with transactional-update ([#417](https://github.com/avaleror/rodeo-cli/issues/417)) ([#431](https://github.com/avaleror/rodeo-cli/issues/431)) ([de18524](https://github.com/avaleror/rodeo-cli/commit/de18524383ced1901c08a8134f24aeb1814f0602))


### Bug Fixes

* **player:** stop saying 'Checking your work' while the next chapter sets up ([#377](https://github.com/avaleror/rodeo-cli/issues/377)) ([4968afc](https://github.com/avaleror/rodeo-cli/commit/4968afc2ac7c83e1d667513ff4533147546810c4))
* **pricing:** price single-AZ EBS and read GB-month units ([#423](https://github.com/avaleror/rodeo-cli/issues/423)) ([#430](https://github.com/avaleror/rodeo-cli/issues/430)) ([b6edf36](https://github.com/avaleror/rodeo-cli/commit/b6edf364ed96dc4dac36b251f98c3b320b764353))
* **registration:** deregister cloud images with registercloudguest --clean ([#417](https://github.com/avaleror/rodeo-cli/issues/417)) ([#429](https://github.com/avaleror/rodeo-cli/issues/429)) ([209aa72](https://github.com/avaleror/rodeo-cli/commit/209aa7203053409c96409f87c4f1f83cf22a2ecc))
* **secrets:** keep shipped secrets when the host's file lacks the harvester keys ([#417](https://github.com/avaleror/rodeo-cli/issues/417)) ([#428](https://github.com/avaleror/rodeo-cli/issues/428)) ([dae785f](https://github.com/avaleror/rodeo-cli/commit/dae785f1359da4e18c9c43ee0a53489c261a0037))

## [0.47.0](https://github.com/avaleror/rodeo-cli/compare/v0.46.1...v0.47.0) (2026-12-15)


### Features

* **lever:** bundled harvester-2n, test and harvester-ha plans on lever ([#414](https://github.com/avaleror/rodeo-cli/issues/414)) ([c09caf4](https://github.com/avaleror/rodeo-cli/commit/c09caf4c6a9249b1133299e726dc53a4e3ad2f9d))
* **lever:** bundled rancher, rancher-test, virt-workshop-2n and virt-rodeo plans on lever ([#412](https://github.com/avaleror/rodeo-cli/issues/412)) ([d6ed4aa](https://github.com/avaleror/rodeo-cli/commit/d6ed4aa0a6c8b8206d3509863841a7f3250de8f0))
* **lever:** bundled virt-workshop plan on lever ([#418](https://github.com/avaleror/rodeo-cli/issues/418)) ([0ebd58e](https://github.com/avaleror/rodeo-cli/commit/0ebd58e60f13bf943295b316315371f57ae7a11a))
* **lever:** suse-edge and suse-telco on provisioner lever, contract v0.5 ([#411](https://github.com/avaleror/rodeo-cli/issues/411)) ([8f07980](https://github.com/avaleror/rodeo-cli/commit/8f079803ce91fadabb82a505d44bf5edee0f4cfe))
* **lever:** the full rancher profile on provisioner lever ([#408](https://github.com/avaleror/rodeo-cli/issues/408)) ([4b1c1c0](https://github.com/avaleror/rodeo-cli/commit/4b1c1c00ef7ca9a57581bd51651ebc6b04c3195d))


### Bug Fixes

* **edge:** wait for the eib VM's SSH before populating Hauler ([#419](https://github.com/avaleror/rodeo-cli/issues/419)) ([06f6f5d](https://github.com/avaleror/rodeo-cli/commit/06f6f5de9c02a0f28420e5f918cecf9a4fb7886b))
* **kvm_host:** storage.backend nvme on a host without AWS instance-store disks ([#415](https://github.com/avaleror/rodeo-cli/issues/415)) ([4fddb73](https://github.com/avaleror/rodeo-cli/commit/4fddb73d24a7350993c93b7bc8bbd988f42250a6))
* **lever:** rebuild a running pool whose directory a mount hid ([#416](https://github.com/avaleror/rodeo-cli/issues/416)) ([bdc24ae](https://github.com/avaleror/rodeo-cli/commit/bdc24aea99f0b2c3e4b6f507c30d9a4ab93617d4))
* rodeo start takes VM names, clean removes telco's leftovers ([#413](https://github.com/avaleror/rodeo-cli/issues/413)) ([36e104d](https://github.com/avaleror/rodeo-cli/commit/36e104d1d9449f6abf19b7ed91b0ca4590ea33f8))

## [0.46.1](https://github.com/avaleror/rodeo-cli/compare/v0.46.0...v0.46.1) (2026-12-14)


### Features

* **fleet:** fleet up --provisioner lever ([#405](https://github.com/avaleror/rodeo-cli/issues/405)) ([#406](https://github.com/avaleror/rodeo-cli/issues/406)) ([baa95eb](https://github.com/avaleror/rodeo-cli/commit/baa95ebc1a984a0751ee59def6b75c6f00fb4028))


### Bug Fixes

* **lever:** a vms re-run keeps autostart on a finished lab ([#399](https://github.com/avaleror/rodeo-cli/issues/399)) ([#401](https://github.com/avaleror/rodeo-cli/issues/401)) ([a79afdb](https://github.com/avaleror/rodeo-cli/commit/a79afdb456e39ee37d82034cc9b5c84a29aad2e1))
* **lever:** put lever's files on the instance-store pool ([#402](https://github.com/avaleror/rodeo-cli/issues/402)) ([#403](https://github.com/avaleror/rodeo-cli/issues/403)) ([a603a69](https://github.com/avaleror/rodeo-cli/commit/a603a69a3a6e2676a177db81f92ca28cb865aece))

## [0.46.0](https://github.com/avaleror/rodeo-cli/compare/v0.45.0...v0.46.0) (2026-12-13)


### Features

* **fleet:** spares, 200-lab workshops, resume without flags, fail fast on a stuck Harvester join and keep its evidence ([#387](https://github.com/avaleror/rodeo-cli/issues/387)) ([a3cf90f](https://github.com/avaleror/rodeo-cli/commit/a3cf90f9afdf5324ab4fc9921acecce98e5bac8a))
* **lever:** Harvester labs on provisioner lever ([#396](https://github.com/avaleror/rodeo-cli/issues/396)) ([#398](https://github.com/avaleror/rodeo-cli/issues/398)) ([d404eeb](https://github.com/avaleror/rodeo-cli/commit/d404eeb28b1de36e55cc64aa640e653859d34911))
* **lever:** plan reports a NAT range that overlaps a host interface ([#395](https://github.com/avaleror/rodeo-cli/issues/395)) ([#397](https://github.com/avaleror/rodeo-cli/issues/397)) ([e4f575e](https://github.com/avaleror/rodeo-cli/commit/e4f575e3549f4f70d535feeaf217bd8db9b14729))


### Bug Fixes

* **fleet:** write workshop.yaml and the job file whole or not at all ([#389](https://github.com/avaleror/rodeo-cli/issues/389)) ([#392](https://github.com/avaleror/rodeo-cli/issues/392)) ([b7977f2](https://github.com/avaleror/rodeo-cli/commit/b7977f20d60d71dad5a9eede390df520cf2f40f3))
* **lever:** build the cloud-init seeds byte for byte the same under lever ([#383](https://github.com/avaleror/rodeo-cli/issues/383)) ([4fcb622](https://github.com/avaleror/rodeo-cli/commit/4fcb6223098439240bd85c1cef2300e0e35f8f86))
* **status:** no cluster VIP line on a lab without Harvester ([#384](https://github.com/avaleror/rodeo-cli/issues/384)) ([845b3ac](https://github.com/avaleror/rodeo-cli/commit/845b3ac2df257c6610c78de19edad6cb36b8e3f0))


### Performance

* **fleet:** fleet up talks to up to 32 labs at a time after the deploy ([#390](https://github.com/avaleror/rodeo-cli/issues/390)) ([#393](https://github.com/avaleror/rodeo-cli/issues/393)) ([94fb292](https://github.com/avaleror/rodeo-cli/commit/94fb292f566126c55fcef34c9b757e4eb5d4c28f))


### Refactoring

* one commit-SHA check, and the resume note on workshop.yaml comments ([#391](https://github.com/avaleror/rodeo-cli/issues/391)) ([#394](https://github.com/avaleror/rodeo-cli/issues/394)) ([52d9cc8](https://github.com/avaleror/rodeo-cli/commit/52d9cc8e2fa862ae6eb75945ec76e6928e425df0))

## [0.45.0](https://github.com/avaleror/rodeo-cli/compare/v0.44.0...v0.45.0) (2026-12-11)


### Features

* **lever:** apply and destroy one stack on one host ([#374](https://github.com/avaleror/rodeo-cli/issues/374)) ([1cc1560](https://github.com/avaleror/rodeo-cli/commit/1cc1560b3b2abbe560c3f045b5d7a4b46aa1f02d))
* **lever:** contract v0.3 and rodeo clean through lever destroy ([#376](https://github.com/avaleror/rodeo-cli/issues/376)) ([79f27be](https://github.com/avaleror/rodeo-cli/commit/79f27bee0c263a786f3f190865117db64e19a2e0))
* **lever:** plan reports a NAT range that overlaps an active network ([#380](https://github.com/avaleror/rodeo-cli/issues/380)) ([df87468](https://github.com/avaleror/rodeo-cli/commit/df874684762636566a490d21b69015c78b33deaf))
* **lever:** provisioner flag and the vms phase hook, no profile on lever yet ([#375](https://github.com/avaleror/rodeo-cli/issues/375)) ([b3d1075](https://github.com/avaleror/rodeo-cli/commit/b3d10755499e71f1e503f3439b8569d3d2a08d65))
* **lever:** rancher-test on lever (lever phase 4c) ([#379](https://github.com/avaleror/rodeo-cli/issues/379)) ([08a1256](https://github.com/avaleror/rodeo-cli/commit/08a12560f0cf31a7ad5eb67e4e824ae80380993c))
* **lever:** rodeo up writes the lab's lever inventory beside its state ([#371](https://github.com/avaleror/rodeo-cli/issues/371)) ([59b03de](https://github.com/avaleror/rodeo-cli/commit/59b03ded33e9258cac6c54fa0e45dcd30dce74bc))


### Bug Fixes

* **lever:** hardening from the [#378](https://github.com/avaleror/rodeo-cli/issues/378) review (T2 to T5) ([#381](https://github.com/avaleror/rodeo-cli/issues/381)) ([80e63d2](https://github.com/avaleror/rodeo-cli/commit/80e63d28f45afbf1290d9a15fac4e8d9ff5ef5c9))
* **player:** keep the rest of a step after a stray &lt;/div&gt; ([#368](https://github.com/avaleror/rodeo-cli/issues/368)) ([3fdb21d](https://github.com/avaleror/rodeo-cli/commit/3fdb21d5e21ecdf0d41f1a337b6c695f1121c886))
* **virt-rodeo:** create the prod/default KeyPair the track expects ([#369](https://github.com/avaleror/rodeo-cli/issues/369)) ([f061e1a](https://github.com/avaleror/rodeo-cli/commit/f061e1a881af6ba8a3d68c2b4ad212bd4a1143b0))


### Documentation

* **lever:** short plan on main, matching the code ([#382](https://github.com/avaleror/rodeo-cli/issues/382)) ([c8e8200](https://github.com/avaleror/rodeo-cli/commit/c8e8200a422236cd0eead79983f1bd663a830c36))

## [0.44.0](https://github.com/avaleror/rodeo-cli/compare/v0.43.1...v0.44.0) (2026-12-09)


### Features

* **fleet:** fleet up shows every lab's deploy state on the instructor page ([#332](https://github.com/avaleror/rodeo-cli/issues/332)) ([cc775da](https://github.com/avaleror/rodeo-cli/commit/cc775da21d8f4cc8fc7d12ecb77d3ef7e523473c))


### Bug Fixes

* **fleet:** students reach a lab only through the player, on rodeocli.com by default ([#365](https://github.com/avaleror/rodeo-cli/issues/365)) ([1a867ec](https://github.com/avaleror/rodeo-cli/commit/1a867ec8e0e412ad3d11116241442b1cc680022a))


### Upgrade notes

* The student portal publishes only each lab's player link, never admin URLs or passwords. A fleet with a portal and no player (`--no-player`, `player: false`, GCP, static hosts) is refused: use `--no-portal` and hand out access yourself.
* `fleet up` on AWS uses `player.domain: rodeocli.com` when `--player-domain` is not given, and checks the Route 53 zone before provisioning. sslip.io test mode needs `--test-mode`.
* `fleet open-access` opens only the player port (443). A fleet without the player stays reachable from the operator's address only.

### Refactoring

* **fleet:** one portal flag in the fleet up wait loop ([3f3794b](https://github.com/avaleror/rodeo-cli/commit/3f3794bd95ab60b4de1d3ac2ff16bdc2231cf6f2))

## [0.43.1](https://github.com/avaleror/rodeo-cli/compare/v0.43.0...v0.43.1) (2026-12-09)


### Bug Fixes

* **aws:** destroy waits for the instance to let go of the lab security group ([a93aa70](https://github.com/avaleror/rodeo-cli/commit/a93aa709527b1252833cdfb19684c5c54be25e2f))
* **aws:** destroy waits for the instance to let go of the lab security group ([328e79c](https://github.com/avaleror/rodeo-cli/commit/328e79c0f732ba6f09588eabb4f90c8daa68fdad))
* **engine:** the cluster and telco phases stop on a broken definition (G8 follow-up) ([02a193a](https://github.com/avaleror/rodeo-cli/commit/02a193ab40e6279ec76f02ba0129d07957906540))
* **kvm-host:** give lab VMs 300 s to shut down cleanly on a host reboot ([8818acc](https://github.com/avaleror/rodeo-cli/commit/8818acccd1cfdd93c74efd7cc7b5e02494397d6a))
* **runner:** start libvirt-guests in finalise so the first host reboot shuts VMs down cleanly ([5016d04](https://github.com/avaleror/rodeo-cli/commit/5016d04e7e8d4ea67c05e13e567daa30db29467f))
* **runner:** start libvirt-guests in finalise so the first host reboot shuts VMs down cleanly ([7d277ca](https://github.com/avaleror/rodeo-cli/commit/7d277caedf0a3e40fe22206093117e9d8c895113))
* **runner:** stop writing Ansible vars no role reads ([29249dd](https://github.com/avaleror/rodeo-cli/commit/29249ddcd1bf132f91d013f2a794bce943deac65))


### Refactoring

* **aws:** drop the extra suffix on a skipped SG cleanup ([5099ddf](https://github.com/avaleror/rodeo-cli/commit/5099ddf39c0e8d894beecb27f5226c23a6c63ee1))

## [0.43.0](https://github.com/avaleror/rodeo-cli/compare/v0.42.1...v0.43.0) (2026-12-09)


### Features

* builder simplify option ([2ce85cd](https://github.com/avaleror/rodeo-cli/commit/2ce85cd49f343b04d01a593a02cb8483d23f1aa2))
* **builder:** a step-by-step mode that asks a handful of questions ([bc270f0](https://github.com/avaleror/rodeo-cli/commit/bc270f098dfaebae02ad36812ad5b26af37c6918))
* **builder:** install the lab player after a deploy succeeds ([c3454ba](https://github.com/avaleror/rodeo-cli/commit/c3454baa1ae4dacf3306d0a59b19989146a6f90b)), closes [#204](https://github.com/avaleror/rodeo-cli/issues/204)
* **builder:** offer only the deployment targets this host can use, with an Add credentials link ([#203](https://github.com/avaleror/rodeo-cli/issues/203)) ([33c057f](https://github.com/avaleror/rodeo-cli/commit/33c057fc00c1be2423a65f26100e7eb27c71c74a))
* **builder:** start a whole workshop of labs from the deploy dialog ([8b0c6f6](https://github.com/avaleror/rodeo-cli/commit/8b0c6f65b5544441d46fd6e285e3467979209245))
* **builder:** the step-by-step mode does its task, and fits a phone ([c8e43a4](https://github.com/avaleror/rodeo-cli/commit/c8e43a4e63225624a624e2fd4c97c243f1c83f5d))
* **builder:** the step-by-step mode does its task, and fits a phone ([842f984](https://github.com/avaleror/rodeo-cli/commit/842f9848d60e554838ae87a6b307675bbcbba049))
* **builder:** the steps import the repository they asked for ([56601ed](https://github.com/avaleror/rodeo-cli/commit/56601edd454a1f0912a5268bb30662f3fefa372b))
* **fleet:** a lab can come from git while its profile sizes the hosts ([b4578f5](https://github.com/avaleror/rodeo-cli/commit/b4578f5038b247d03ffd3a00ef5200a3954db069))
* **gcp:** open the lab player's port on the managed firewall ([74cfa64](https://github.com/avaleror/rodeo-cli/commit/74cfa64cb8421e43e635a31a78541ceb9c47f56b)), closes [#204](https://github.com/avaleror/rodeo-cli/issues/204)
* **lever:** contract v0.2, stack loader and ownership mark (lever phase 1, PR 1) ([5bd326d](https://github.com/avaleror/rodeo-cli/commit/5bd326d1f0a6320331289823cc8dd81d600ab69d))
* **lever:** contract v0.2, stack loader and ownership mark (lever phase 1, PR 1) ([e69725a](https://github.com/avaleror/rodeo-cli/commit/e69725abe4919b61a1af7e18c24384ef4439ffb3))
* **lever:** identity and byte-stable XML renderer (lever phase 1, PR 2) ([4cfdb62](https://github.com/avaleror/rodeo-cli/commit/4cfdb62b4deea91839a0c3f7f583342197a3148d))
* **lever:** identity and byte-stable XML renderer (lever phase 1, PR 2) ([ac22ccb](https://github.com/avaleror/rodeo-cli/commit/ac22ccb569a11fb1d8e2f834df704fada276ea67))
* **lever:** identity and byte-stable XML renderer (lever phase 1, PR 2) ([791f0e0](https://github.com/avaleror/rodeo-cli/commit/791f0e0b3507bb474d73f3ed51516bf573c1ef3f))
* **lever:** identity and byte-stable XML renderer (lever phase 1, PR 2) ([4e2685f](https://github.com/avaleror/rodeo-cli/commit/4e2685f704599c788bd634f5df92f2c5c1519055))
* **lever:** read-only plan against libvirt (lever phase 1, PR 3) ([d228246](https://github.com/avaleror/rodeo-cli/commit/d228246262e27a053a79103631c0b6a01363bed3))
* **lever:** read-only plan against libvirt (lever phase 1, PR 3) ([ddb2e15](https://github.com/avaleror/rodeo-cli/commit/ddb2e151cb7ee938bc988bf0b6b33c3cb3a5f343))
* player - local chapters ([91fba64](https://github.com/avaleror/rodeo-cli/commit/91fba64d74df355f2e0776c65b4f1c9318bcf289))
* **player:** lay a lab's own chapters out as a track ([81f97b1](https://github.com/avaleror/rodeo-cli/commit/81f97b1b35610ae712e7d1162d29b28c20336bf0)), closes [#204](https://github.com/avaleror/rodeo-cli/issues/204)
* **player:** play a lab's own chapters, and let every deploy install the player ([6d3915a](https://github.com/avaleror/rodeo-cli/commit/6d3915a404bafb02a5d7faa0e0a1af1f67535080)), closes [#204](https://github.com/avaleror/rodeo-cli/issues/204)
* **player:** read the player config from the lab when it has no player.yaml ([3b4cb62](https://github.com/avaleror/rodeo-cli/commit/3b4cb62399b8ea5274298666dddc2fae6f92898d)), closes [#204](https://github.com/avaleror/rodeo-cli/issues/204)
* **remote:** install the lab player on the KVM host it deploys to ([5fb60ac](https://github.com/avaleror/rodeo-cli/commit/5fb60acab537281e64a2d8781bf708f9984b1ddf)), closes [#204](https://github.com/avaleror/rodeo-cli/issues/204)
* **up:** install the lab player at the end of a local deploy ([cae6433](https://github.com/avaleror/rodeo-cli/commit/cae643353bfc297390eb88c3a3afe7a62bcfeb5e)), closes [#204](https://github.com/avaleror/rodeo-cli/issues/204)


### Bug Fixes

* **aws:** a NotFound batch no longer marks running instances terminated ([39c9e6b](https://github.com/avaleror/rodeo-cli/commit/39c9e6b15267e35ff3dba038fbc10d05057fda17))
* **aws:** a NotFound batch no longer marks running instances terminated ([f5a814d](https://github.com/avaleror/rodeo-cli/commit/f5a814def700b910f75c934bf4c69d57911eb7d8))
* CI failures from lazy CLI group and prune fake ([a22e7c0](https://github.com/avaleror/rodeo-cli/commit/a22e7c04fff69b72b583feb9fa1ddca25f294ed5))
* **cli:** escape exception text in the remaining error and warning lines ([07942df](https://github.com/avaleror/rodeo-cli/commit/07942dffaed239ff022227a849960803587dd9d4))
* **cli:** print error text verbatim instead of as Rich markup ([ac3ef30](https://github.com/avaleror/rodeo-cli/commit/ac3ef30923b13115415f790572dfd1f3a699f895))
* **cli:** print error text verbatim instead of as Rich markup ([c328cad](https://github.com/avaleror/rodeo-cli/commit/c328cad34729d5c211ff263c970478aa5b55741e))
* **cost:** charge SUSE Linux instances for every started hour ([62cc8b5](https://github.com/avaleror/rodeo-cli/commit/62cc8b5344bf5d5fba3350591273872be64e3a29))
* **cost:** charge SUSE Linux instances for every started hour ([e2e88c0](https://github.com/avaleror/rodeo-cli/commit/e2e88c0cc239450e3987c1ad08cec0a4bdc5944a))
* **cost:** count SUSE hours that start in the window, at least one per launch ([1bc8af1](https://github.com/avaleror/rodeo-cli/commit/1bc8af14099d5de816d13dc57060980473dd98c0))
* drop unused imports in audit phase1 tests ([e1b7bbf](https://github.com/avaleror/rodeo-cli/commit/e1b7bbfcf1bf66dc53460e886f69a371a3df62a6))
* **kvm-host:** labs come back after a host reboot outside Instruqt (G9) ([fc6b71f](https://github.com/avaleror/rodeo-cli/commit/fc6b71f4e9253a62837de55e98260930282744c9))
* **kvm-host:** labs come back after a host reboot outside Instruqt (G9) ([ff69a30](https://github.com/avaleror/rodeo-cli/commit/ff69a30aae7d8bfcf39bf3b59e68797e2d255049))
* **lever:** read network config on drivers without the inactive flag ([8c31308](https://github.com/avaleror/rodeo-cli/commit/8c31308872788147ab23d217b03b23c1bae4f927))
* **lever:** refuse duplicate NIC boot orders and path-like domain overrides ([adc36ac](https://github.com/avaleror/rodeo-cli/commit/adc36ac91d69bb55e17d8b8b474acf26b3213e53))
* phase-1 audit honesty and lever contract freeze ([19d3ffc](https://github.com/avaleror/rodeo-cli/commit/19d3ffc983a9a0a934c9aa83f964af3d95133384))
* phase-1 audit honesty and lever contract freeze ([50923d7](https://github.com/avaleror/rodeo-cli/commit/50923d7c7e16e7ae5a2c8bd404b949ac8fe2068f))
* **player:** keep "(TLS optional)" a numbered task; "Porque" alone is not "why" ([b6ab901](https://github.com/avaleror/rodeo-cli/commit/b6ab9018fd6f58a4221c2ca04cabbe906e0435ce))
* **player:** recognise translated chapter, task and wrap-up headings ([a8adbbe](https://github.com/avaleror/rodeo-cli/commit/a8adbbe54546f6b091776073254e2457146a5493))
* **player:** recognise translated chapter, task and wrap-up headings ([a6011cb](https://github.com/avaleror/rodeo-cli/commit/a6011cb11626174440e695be6fb00f7cea4e1f0b))
* **player:** say "1 chapter" in the lobby ([b87c073](https://github.com/avaleror/rodeo-cli/commit/b87c073313c575a379e44df90de5e005c1d90930))
* **player:** say "1 chapter" in the lobby ([6c5381f](https://github.com/avaleror/rodeo-cli/commit/6c5381f36107f03bc1eefde55d25e9aa98936d97))
* **runner:** a broken definition fails the deploy instead of a silent fallback (G8) ([88fa2db](https://github.com/avaleror/rodeo-cli/commit/88fa2db9976651f2ccbd4f08b80bdfe24b902375))
* **runner:** a broken definition fails the deploy instead of a silent fallback (G8) ([3cc09ea](https://github.com/avaleror/rodeo-cli/commit/3cc09ea7acdaef89852a1840bd7424c3cb68cd42))
* **runner:** a broken definition fails the deploy instead of a silent fallback (G8) ([e79f3b8](https://github.com/avaleror/rodeo-cli/commit/e79f3b8c00bf727c3658906321edbabebd5064f1))
* **up:** keep a trusted lab trusted when rodeo up --profile reseeds it ([af5b2b1](https://github.com/avaleror/rodeo-cli/commit/af5b2b1d90e2bb303289e273b87940585deb5ab1))
* **up:** keep a trusted lab trusted when rodeo up --profile reseeds it ([cc405a9](https://github.com/avaleror/rodeo-cli/commit/cc405a9999663f8f7e59a47c8ed74f9ca823e90f))
* **up:** keep trust only for the profile the lab came from; leave its plan alone ([98d8ae9](https://github.com/avaleror/rodeo-cli/commit/98d8ae912adfbd2f6573d7d0e956923431c51251))


### Documentation

* **design:** operations, stage 1a of the agentic design ([84b6932](https://github.com/avaleror/rodeo-cli/commit/84b69321f56cea4bd9f618c7355c59cd88d57a0c))
* **design:** operations, stage 1a of the agentic design ([6f9fa5d](https://github.com/avaleror/rodeo-cli/commit/6f9fa5dc61252f197d91def2bb3592c7cbdb29ed))

## [0.42.1](https://github.com/avaleror/rodeo-cli/compare/v0.42.0...v0.42.1) (2026-12-03)


### Refactoring

* **deployment:** one deployment path for rodeo up and rodeo fleet ([#205](https://github.com/avaleror/rodeo-cli/issues/205)) ([#318](https://github.com/avaleror/rodeo-cli/issues/318)) ([7228126](https://github.com/avaleror/rodeo-cli/commit/7228126ce6538d033e1cf18cd758f47f7fdbb80c))

## [0.42.0](https://github.com/avaleror/rodeo-cli/compare/v0.41.1...v0.42.0) (2026-12-02)


### Features

* **mcp:** --allow-destroy for clean and destroy, self-update off the MCP surface ([#319](https://github.com/avaleror/rodeo-cli/issues/319)) ([#320](https://github.com/avaleror/rodeo-cli/issues/320)) ([dfd350a](https://github.com/avaleror/rodeo-cli/commit/dfd350a42926a99a02f922c3eb5098194ed8110b))
* **mcp:** rodeo_up detaches remote and gcp as well as aws ([#324](https://github.com/avaleror/rodeo-cli/issues/324)) ([#325](https://github.com/avaleror/rodeo-cli/issues/325)) ([fd0e51d](https://github.com/avaleror/rodeo-cli/commit/fd0e51de226394b786049cc72dd78eb0cfb5d249))

## [0.41.1](https://github.com/avaleror/rodeo-cli/compare/v0.41.0...v0.41.1) (2026-12-02)


### Bug Fixes

* **cloud:** ledger launch rows carry the AMI platform so cloud cost can price them ([#175](https://github.com/avaleror/rodeo-cli/issues/175)) ([#314](https://github.com/avaleror/rodeo-cli/issues/314)) ([d139d35](https://github.com/avaleror/rodeo-cli/commit/d139d35b76ad65f4f614adbcc77981fce6c5e362))
* **fleet:** deprovision gets the lab profile like provision ([#316](https://github.com/avaleror/rodeo-cli/issues/316)) ([#317](https://github.com/avaleror/rodeo-cli/issues/317)) ([9aec9d1](https://github.com/avaleror/rodeo-cli/commit/9aec9d176a28ede9d6ffd955dc9f66f6b650a59e))

## [0.41.0](https://github.com/avaleror/rodeo-cli/compare/v0.40.1...v0.41.0) (2026-12-02)


### Features

* **cloud:** estimate cost per deployment in rodeo cloud ls ([#175](https://github.com/avaleror/rodeo-cli/issues/175)) ([#308](https://github.com/avaleror/rodeo-cli/issues/308)) ([0a463d0](https://github.com/avaleror/rodeo-cli/commit/0a463d01ff017d2c7ed2c5da5aa4bc5091df4ee8))
* **cloud:** local cost ledger of launched and terminated instances ([#175](https://github.com/avaleror/rodeo-cli/issues/175)) ([#311](https://github.com/avaleror/rodeo-cli/issues/311)) ([fb8619d](https://github.com/avaleror/rodeo-cli/commit/fb8619da28fd774d3070e49a01a7dacb30797cd6))
* **cloud:** rodeo cloud cost --mine from the local ledger ([#175](https://github.com/avaleror/rodeo-cli/issues/175)) ([#312](https://github.com/avaleror/rodeo-cli/issues/312)) ([35aaf50](https://github.com/avaleror/rodeo-cli/commit/35aaf5039f771be6f906e413959a9d6c82b589d3))
* **cloud:** tracking block for kind, event and cost center tags ([#175](https://github.com/avaleror/rodeo-cli/issues/175)) ([#310](https://github.com/avaleror/rodeo-cli/issues/310)) ([064771b](https://github.com/avaleror/rodeo-cli/commit/064771bc64da6f7d25853de492b87123ba6c248d))

## [0.40.1](https://github.com/avaleror/rodeo-cli/compare/v0.40.0...v0.40.1) (2026-12-01)


### Bug Fixes

* **aws:** a failed terminate keeps the lab key pair ([#281](https://github.com/avaleror/rodeo-cli/issues/281)) ([#293](https://github.com/avaleror/rodeo-cli/issues/293)) ([d44ea6d](https://github.com/avaleror/rodeo-cli/commit/d44ea6d776db8a4595699face39645ef6aaeb495))
* **aws:** cloud prune reports a failed reservation cancel ([#299](https://github.com/avaleror/rodeo-cli/issues/299)) ([168b604](https://github.com/avaleror/rodeo-cli/commit/168b60462c25690a226b0e7c9eaa8d3b4d807f00)), closes [#284](https://github.com/avaleror/rodeo-cli/issues/284)
* **engine:** reconcile resets only the vms phase on memory or vCPU drift ([#287](https://github.com/avaleror/rodeo-cli/issues/287)) ([#305](https://github.com/avaleror/rodeo-cli/issues/305)) ([1d62c0b](https://github.com/avaleror/rodeo-cli/commit/1d62c0bc0e8f621f706b9814a1c6fcd3d85612fe))
* **fleet:** fleet dns skips hosts that are gone ([#283](https://github.com/avaleror/rodeo-cli/issues/283)) ([#294](https://github.com/avaleror/rodeo-cli/issues/294)) ([67c3f19](https://github.com/avaleror/rodeo-cli/commit/67c3f19f418c4d21971a8dfaf7cf11587c2f388d))
* **fleet:** publish, open-access and deploy honour a failed rodeo up ([#298](https://github.com/avaleror/rodeo-cli/issues/298)) ([6c9d6fd](https://github.com/avaleror/rodeo-cli/commit/6c9d6fd18c465d568fc789bf6d5ce925fea92b3e)), closes [#282](https://github.com/avaleror/rodeo-cli/issues/282)
* **gcp:** an adopted lab is yours in cloud ls and cloud destroy ([#300](https://github.com/avaleror/rodeo-cli/issues/300)) ([3aeb306](https://github.com/avaleror/rodeo-cli/commit/3aeb306e58bb6486242481efa153bc3f44634b7a)), closes [#285](https://github.com/avaleror/rodeo-cli/issues/285)
* **pxe:** verify Harvester PXE artifacts and the ISO against pinned sha512 ([#286](https://github.com/avaleror/rodeo-cli/issues/286)) ([#302](https://github.com/avaleror/rodeo-cli/issues/302)) ([519b25f](https://github.com/avaleror/rodeo-cli/commit/519b25facc954ebce893a10257b263b082aca77a))
* **rancher:** skip the K3s installer when K3s already runs the wanted version ([#287](https://github.com/avaleror/rodeo-cli/issues/287)) ([#303](https://github.com/avaleror/rodeo-cli/issues/303)) ([45a3b3c](https://github.com/avaleror/rodeo-cli/commit/45a3b3c125ba228d31c694de2f2a8bd2ff1eb9a1))
* start and stop exit 1 when a VM fails ([#288](https://github.com/avaleror/rodeo-cli/issues/288)) ([#295](https://github.com/avaleror/rodeo-cli/issues/295)) ([7ae159e](https://github.com/avaleror/rodeo-cli/commit/7ae159e80bcd24e6abbe923a4bac68310f63bfb1))


### Documentation

* fix drift found in the 2026-12-01 audit ([#301](https://github.com/avaleror/rodeo-cli/issues/301)) ([fde4423](https://github.com/avaleror/rodeo-cli/commit/fde44239dfa32ba348763495f29ed61900c2bcb6)), closes [#289](https://github.com/avaleror/rodeo-cli/issues/289)

## [0.40.0](https://github.com/avaleror/rodeo-cli/compare/v0.39.1...v0.40.0) (2026-12-01)


### Features

* **lab-in-a-box:** leave unanswered secrets to lab-in-a-box; add a h… ([7b67288](https://github.com/avaleror/rodeo-cli/commit/7b67288544e11291429919c48ebfceb668a53f5d))
* **lab-in-a-box:** leave unanswered secrets to lab-in-a-box; add a host-wide secrets file ([2b6f015](https://github.com/avaleror/rodeo-cli/commit/2b6f015b5ccb9e556c9ad767b34c6d5a6bbe8d7b))


### Bug Fixes

* harden lab defaults for Gitea and the workshop NFS target ([#290](https://github.com/avaleror/rodeo-cli/issues/290)) ([a0f143e](https://github.com/avaleror/rodeo-cli/commit/a0f143e80845e2bff692eb372db7f0f85ef8f777))

## [0.39.1](https://github.com/avaleror/rodeo-cli/compare/v0.39.0...v0.39.1) (2026-12-01)


### Bug Fixes

* **fleet:** rancher fleets run the player and show Rancher only ([#276](https://github.com/avaleror/rodeo-cli/issues/276)) ([016dbee](https://github.com/avaleror/rodeo-cli/commit/016dbee0e35df9ac864bac862859a527e4eb7bf9)), closes [#223](https://github.com/avaleror/rodeo-cli/issues/223)
* **fleet:** status and diagnose flag a host whose rodeo up failed ([#275](https://github.com/avaleror/rodeo-cli/issues/275)) ([4b03352](https://github.com/avaleror/rodeo-cli/commit/4b033522a6582f020df290d4f62677cc5aca39fa)), closes [#222](https://github.com/avaleror/rodeo-cli/issues/222)
* hints and docs from the 2026-11-25 live run reports ([#277](https://github.com/avaleror/rodeo-cli/issues/277)) ([3b41933](https://github.com/avaleror/rodeo-cli/commit/3b41933b0ab3ce79d7885ba382b83d534abdcf5d)), closes [#224](https://github.com/avaleror/rodeo-cli/issues/224) [#225](https://github.com/avaleror/rodeo-cli/issues/225) [#226](https://github.com/avaleror/rodeo-cli/issues/226) [#227](https://github.com/avaleror/rodeo-cli/issues/227)

## [0.39.0](https://github.com/avaleror/rodeo-cli/compare/v0.38.0...v0.39.0) (2026-11-30)


### Features

* **fleet:** suse-telco gets its SL Micro base image from the images bucket ([#267](https://github.com/avaleror/rodeo-cli/issues/267)) ([9401f36](https://github.com/avaleror/rodeo-cli/commit/9401f3670bdfbcb94438f528fd1cf607fdd14c43))


### Bug Fixes

* **fleet:** lab-images-upload also puts suse-telco's SL Micro base image ([#272](https://github.com/avaleror/rodeo-cli/issues/272)) ([1d6d72e](https://github.com/avaleror/rodeo-cli/commit/1d6d72e86046d721b3336e41e8bb3b10750a2df4))

## [0.38.0](https://github.com/avaleror/rodeo-cli/compare/v0.37.0...v0.38.0) (2026-11-30)


### Features

* **aws:** spread fleet labs over a geo's regions, m8id first, capacity reserved first ([#268](https://github.com/avaleror/rodeo-cli/issues/268)) ([c14d0f7](https://github.com/avaleror/rodeo-cli/commit/c14d0f79733d6bb969ab7ef5e93a6ef969bf5977))

## [0.37.0](https://github.com/avaleror/rodeo-cli/compare/v0.36.0...v0.37.0) (2026-11-28)


### Features

* **aws:** CloudWatch alarm terminates a host its dead-man switch missed ([#265](https://github.com/avaleror/rodeo-cli/issues/265)) ([41fdf0c](https://github.com/avaleror/rodeo-cli/commit/41fdf0cb80468eb027db6c2af60b9b7825a3a9c2))
* **player:** suse-edge and suse-telco run their rodeo tracks ([#262](https://github.com/avaleror/rodeo-cli/issues/262)) ([4a9bca4](https://github.com/avaleror/rodeo-cli/commit/4a9bca4602f31fd34612719380d21ea70cd7332e))


### Bug Fixes

* **aws:** prune terminates instances the dead-man switch missed ([#263](https://github.com/avaleror/rodeo-cli/issues/263)) ([75764a6](https://github.com/avaleror/rodeo-cli/commit/75764a6b4becba95303cc95184d4d162e45c7c75))

## [0.36.0](https://github.com/avaleror/rodeo-cli/compare/v0.35.0...v0.36.0) (2026-11-27)


### Features

* **player:** Gitea tabs, telco site consoles, credentials from the lab's secrets ([#261](https://github.com/avaleror/rodeo-cli/issues/261)) ([eb2a1cd](https://github.com/avaleror/rodeo-cli/commit/eb2a1cddc154aff87bcdda0ee87880fe5b9c9e74))
* **player:** suse-edge and suse-telco workshops run in the student UI ([#252](https://github.com/avaleror/rodeo-cli/issues/252)) ([d645a27](https://github.com/avaleror/rodeo-cli/commit/d645a2760448145cec40123c15c320d8ebec824b))


### Bug Fixes

* **aws:** stale lab key sweep leaves keys younger than 2 h alone ([#256](https://github.com/avaleror/rodeo-cli/issues/256)) ([f1e4f92](https://github.com/avaleror/rodeo-cli/commit/f1e4f9244ec29426a446268705bbc0bc761ca3bc))
* **docs:** keep the rodeocli.com custom domain on every deploy ([#253](https://github.com/avaleror/rodeo-cli/issues/253)) ([cb829a3](https://github.com/avaleror/rodeo-cli/commit/cb829a32e308f8a59c52e3f29a1815168456a1dc))
* **elemental:** wait for rancher-webhook before the operator install ([#257](https://github.com/avaleror/rodeo-cli/issues/257)) ([7655584](https://github.com/avaleror/rodeo-cli/commit/7655584bc6ea5a742330c4c5ed5c3762c32720eb))
* **fleet:** open-access help no longer offers student SSH on 2222 ([#259](https://github.com/avaleror/rodeo-cli/issues/259)) ([501a308](https://github.com/avaleror/rodeo-cli/commit/501a3081a53e3bdc40c1d1d7e02fbf4e48c18e39))
* **hauler:** elemental RPMs survive upstream rebuilds ([#258](https://github.com/avaleror/rodeo-cli/issues/258)) ([8a9f812](https://github.com/avaleror/rodeo-cli/commit/8a9f812be3de068c52e0acab545eeec17ab1d1ad))
* **suse-edge:** only player fleets get the student key in edge3/edge4 ([#260](https://github.com/avaleror/rodeo-cli/issues/260)) ([3bd2bc6](https://github.com/avaleror/rodeo-cli/commit/3bd2bc6a995baa0d63f103dd2e61343011379762))
* **up:** example plans no longer block rodeo up --target aws on placeholders ([#251](https://github.com/avaleror/rodeo-cli/issues/251)) ([e8e1409](https://github.com/avaleror/rodeo-cli/commit/e8e14095991c2b8d6ca9174a6a729f8fbc03205a))


### Documentation

* match the site to the 12 profiles and five targets ([#235](https://github.com/avaleror/rodeo-cli/issues/235)) ([95c412c](https://github.com/avaleror/rodeo-cli/commit/95c412c2b80e59e79318fb57291b510fda4d4be1))

## [0.35.0](https://github.com/avaleror/rodeo-cli/compare/v0.34.0...v0.35.0) (2026-11-27)


### Changed behaviour

* **Every rodeo fleet is a workshop.** Fleets on AWS whose lab profile has a `player.yaml` now run the student UI (the rodeo player) by default; students reach their lab through it only, and `fleet open-access` opens 443 only. Opt out with `player: false` in workshop.yaml or `fleet up --no-player`. `kvm-hosts` fleets, profiles without a `player.yaml`, static hosts and GCP keep the old behaviour. See `docs/player.md`.
* **Students no longer get SSH.** `portal.student_ssh` is gone (an old `student_ssh: true` is ignored), the portal serves no key, and `open-access` closes port 2222 and any rule an older release left on it.
* **New workshops get `provider.per_host_ssh_key: true`**, and with `player.domain` the claim portal is `portal-<random id>.<zone>` instead of sslip.io.
* **Fleet instance size follows `lab.profile`** (#228): rancher fleets get m8id.4xlarge instead of m8id.8xlarge, `kvm-hosts` fleets m7i.2xlarge.

### Features

* **fleet:** every workshop fleet runs the student UI, no student SSH, portal under the event zone ([#249](https://github.com/avaleror/rodeo-cli/issues/249)) ([a30f972](https://github.com/avaleror/rodeo-cli/commit/a30f972fcfcc47c80c1245be0c35177a32d050e9))
* **fleet:** fleet up runs the lab player steps ([#242](https://github.com/avaleror/rodeo-cli/issues/242)) ([a65489e](https://github.com/avaleror/rodeo-cli/commit/a65489e90fdaf765f97cb7a5818acd2e8bda948f))
* **fleet:** provider.per_host_ssh_key, one root key per lab host (R7) ([18bd251](https://github.com/avaleror/rodeo-cli/commit/18bd251cc448db8e0fa3b6cb94ae830050dcaa88))
* **fleet:** rodeo fleet operator, run fleet commands from a cloud host ([#247](https://github.com/avaleror/rodeo-cli/issues/247)) ([9063eba](https://github.com/avaleror/rodeo-cli/commit/9063eba7c085d2d7e5b7cc3751275dc22fbd7b19))
* **fleet:** rodeo fleet player-setup and the player port in open-access ([93bb104](https://github.com/avaleror/rodeo-cli/commit/93bb104bc74b556f21afc6cf7c0b2344de39b38f))
* **fleet:** rodeo fleet preflight, read-only checks before an event ([#244](https://github.com/avaleror/rodeo-cli/issues/244)) ([aa44873](https://github.com/avaleror/rodeo-cli/commit/aa44873c96dd64aa5356df9838eed1a6fc19ad9d))
* **player:** a window a student can follow without a presenter ([6fe9f87](https://github.com/avaleror/rodeo-cli/commit/6fe9f87b50fea8a407f7b1fc6e93ea57ad3b14b9))
* **player:** lab player for the virt rodeo on our own fleet ([4bdea32](https://github.com/avaleror/rodeo-cli/commit/4bdea32bfb80e61aac33df6abea1fc771607dfcb))
* **player:** lab login, one access link and per-host cookies ([00a7962](https://github.com/avaleror/rodeo-cli/commit/00a7962eb51f54b0ee7843ab6a9d56c11cd81270))
* **player:** limit wrong lab links per address ([#241](https://github.com/avaleror/rodeo-cli/issues/241)) ([e3cfdb5](https://github.com/avaleror/rodeo-cli/commit/e3cfdb5388c325e6fec151e4c5659ce39ca92fd6))
* **player:** locked first-check results; render the track as written ([160a52c](https://github.com/avaleror/rodeo-cli/commit/160a52c63bd3203c46135636bf73e1bc627eb2b6))
* **player:** loopback web app with assignment, tabs and Check/Next/Skip ([9affb6e](https://github.com/avaleror/rodeo-cli/commit/9affb6eec2ed3e12431488bad92236b983ca7097))
* **player:** owned DNS zone, Route 53 names and one wildcard cert per event ([6ccb1ad](https://github.com/avaleror/rodeo-cli/commit/6ccb1ad134fff319036fb63d20bd960e245b4d06))
* **player:** per-product player profile in the lab profile's player.yaml ([#245](https://github.com/avaleror/rodeo-cli/issues/245)) ([41d374a](https://github.com/avaleror/rodeo-cli/commit/41d374a6dcb02d39c8ad29ae709c73e7b846932e))
* **player:** redesign the lab UI (light, dark and auto themes) ([#240](https://github.com/avaleror/rodeo-cli/issues/240)) ([9504ba3](https://github.com/avaleror/rodeo-cli/commit/9504ba341a7ac8bb7fa0b752c2152a6e4b4c65ad))
* **player:** rodeo player setup/serve/test on the lab host ([1123b0e](https://github.com/avaleror/rodeo-cli/commit/1123b0e0de3b2e119e97f06916c0f8c066b3ad3b))
* **player:** sandbox the root player service ([dfd5b5d](https://github.com/avaleror/rodeo-cli/commit/dfd5b5d76c9446b96b74d5f99fdeb44612e557fb))
* **player:** student flow with lobby, chapter covers and a foldable guide ([#246](https://github.com/avaleror/rodeo-cli/issues/246)) ([daedde8](https://github.com/avaleror/rodeo-cli/commit/daedde8fde538a688f5da4fa4959f55f97c26a14))
* **player:** visible Skip chapter button ([4657fd2](https://github.com/avaleror/rodeo-cli/commit/4657fd290209bf9a463f723e92201228fd99b21d))
* **portal:** opt-in "Open your lab" card for labs with the player ([e3df453](https://github.com/avaleror/rodeo-cli/commit/e3df4534350f60b4e74df21e8bcdb08497de4ac0))
* **virt-rodeo:** SLES images from a private bucket, chapter 3 passes ([73cf94f](https://github.com/avaleror/rodeo-cli/commit/73cf94fc92c003fddd71aff270f133dfff80e8d3))


### Bug Fixes

* **apply:** don't treat the lab's own folders as hosts ([#231](https://github.com/avaleror/rodeo-cli/issues/231)) ([64b8f27](https://github.com/avaleror/rodeo-cli/commit/64b8f273362a803d6bc845b20ffc52a7a6fc01da))
* **aws:** keep polling when a just-launched instance is not visible yet ([#232](https://github.com/avaleror/rodeo-cli/issues/232)) ([f85beb1](https://github.com/avaleror/rodeo-cli/commit/f85beb124c96f03d08c40b1edf98e55fb17e25b8))
* **aws:** wait for SLES PAYG repo registration before deploying ([#230](https://github.com/avaleror/rodeo-cli/issues/230)) ([0319923](https://github.com/avaleror/rodeo-cli/commit/0319923b68da4c3acd0db03e9df03258f71efacc))
* clean up what the dead-man switch leaves behind (DNS names, security groups, key pairs) ([#248](https://github.com/avaleror/rodeo-cli/issues/248)) ([36f9bde](https://github.com/avaleror/rodeo-cli/commit/36f9bde005bdbed94a4e23527c4b69af08a6075a))
* **fleet:** deploy keeps rodeo up's real exit code; status stops calling a failed lab done ([4399952](https://github.com/avaleror/rodeo-cli/commit/43999522fe56a3634c921096b31b11bfd78dc210))
* **fleet:** deprovision crashed reading provider_id from FleetHost ([4cff091](https://github.com/avaleror/rodeo-cli/commit/4cff0917a250d001ee817684513ac08a8cfa6a68))
* **fleet:** size instance_tier by the workshop's lab.profile ([#228](https://github.com/avaleror/rodeo-cli/issues/228)) ([211c2f5](https://github.com/avaleror/rodeo-cli/commit/211c2f5ebe0f85ebe1f2fd6655e98157c1e102b0))
* **player:** Caddy off :80, no firewalld reload (found live) ([bbca13d](https://github.com/avaleror/rodeo-cli/commit/bbca13dcf6aa574a34e865cd1dc403cbad614bd2))
* **player:** cert propagation on the zone's nameservers; staging certs kept apart ([686e81a](https://github.com/avaleror/rodeo-cli/commit/686e81a7ac603f7512183050db678a4212ab5f79))
* **player:** fleet hosts keep the kubeconfig in the SSH user's home; lab-images links outlived by deploys ([3e63f59](https://github.com/avaleror/rodeo-cli/commit/3e63f5937c3a8d924e38a142fa779cd9e70b9391))
* **player:** give root the track's kubeconfig path on fleet hosts ([e4a2cd8](https://github.com/avaleror/rodeo-cli/commit/e4a2cd8df1ee53f4ed46eca867bdb9c6d79eeca2))
* **player:** kubeconfig lookup skips an unreadable home; test no longer reads the real /root ([d2d64e4](https://github.com/avaleror/rodeo-cli/commit/d2d64e4bb1ebd8b75550b2e9cc4d9bc258329920))
* **player:** load each tab's iframe on first view ([877e70c](https://github.com/avaleror/rodeo-cli/commit/877e70c959aaf54f04bb1fcad78c396d516ed2fa))
* **player:** track links point to the lab's own addresses ([#243](https://github.com/avaleror/rodeo-cli/issues/243)) ([335e2ff](https://github.com/avaleror/rodeo-cli/commit/335e2ff05b2c060a3eb3879599abd37827e7e6a4))
* **player:** pass the browser's Host to Harvester and Rancher ([305278f](https://github.com/avaleror/rodeo-cli/commit/305278fb9f9c30cd19d04c24cc978b8b5719bf7e))
* **player:** review notes: no /api/back, locked state, no ticket in Referer ([b6c4f9e](https://github.com/avaleror/rodeo-cli/commit/b6c4f9e09bcc19996097c042a0d175720a9026ad))
* **player:** serve the track's images at /assets/ ([2cc4d1b](https://github.com/avaleror/rodeo-cli/commit/2cc4d1b618b248c9a70d61c30b47091489b773d4))
* **portal:** with the player, publish one link and open 443 only ([b07d31d](https://github.com/avaleror/rodeo-cli/commit/b07d31d1e7778ce3235a31214a88d31e9433075c))
* **up:** treat EC2 hosts deployed as baremetal as NVMe hosts ([#229](https://github.com/avaleror/rodeo-cli/issues/229)) ([d02816c](https://github.com/avaleror/rodeo-cli/commit/d02816cf67dc37383e33c4675d95c849c9121cb9))
* **virt-rodeo:** chapter 4 works, and Skip runs skipped chapters' setup ([d19e071](https://github.com/avaleror/rodeo-cli/commit/d19e07174deb2b073a230e7fcf8459cf39697e14))
* **virt-rodeo:** custom scripts find the kubeconfig in the invoking user's home ([18b5813](https://github.com/avaleror/rodeo-cli/commit/18b5813339986136058f7df02857e940cb6e8014))
* **virt-rodeo:** keep licensed SLES images inside the lab ([ab57b15](https://github.com/avaleror/rodeo-cli/commit/ab57b1512c402c622dc60a0d5dc91296d729b6d6))
* **virt-rodeo:** keep the backup image on the VM disk, boot-safe fstab ([900ada7](https://github.com/avaleror/rodeo-cli/commit/900ada794aeaa1601c8429e06682c4c61b855576))


### Documentation

* add multi-language support and a zh-TW translation ([7b71eed](https://github.com/avaleror/rodeo-cli/commit/7b71eedb53b661dca37f7f8a23001a9e8ffb09f4))
* **player:** the lab player, test mode and a fleet on an owned DNS zone ([b80e76d](https://github.com/avaleror/rodeo-cli/commit/b80e76dc549997b051ebdf400fa2513ae57378b3))
* **zh-TW:** add Traditional Chinese translation of the docs site ([e64e3f6](https://github.com/avaleror/rodeo-cli/commit/e64e3f6a79d09b4a3866b9277e654325e3a7202c))
* **zh-TW:** translate the 0.34.0 changes to fleet, get-started, install and plan ([c89e83b](https://github.com/avaleror/rodeo-cli/commit/c89e83b32250e684a2555da6be6a7946de757439))
* **zh-TW:** use Taiwan terms for "save" and "mirror" ([a219ff7](https://github.com/avaleror/rodeo-cli/commit/a219ff777a9fabc92a818872e6b25f3fcf397c9b))

## [0.34.0](https://github.com/avaleror/rodeo-cli/compare/v0.33.0...v0.34.0) (2026-11-24)


### Features

* **aws:** destroy only your own deployment in a shared account ([#175](https://github.com/avaleror/rodeo-cli/issues/175)) ([3ad8aa0](https://github.com/avaleror/rodeo-cli/commit/3ad8aa06e5b74606f98e9e85ee81e6e46bd6696f))
* **aws:** destroy only your own deployment in a shared account ([#175](https://github.com/avaleror/rodeo-cli/issues/175)) ([03183e5](https://github.com/avaleror/rodeo-cli/commit/03183e5fdb354dd59ca885a400de0a7d895480a8))
* **gcp:** destroy only your own deployment in a shared project ([#175](https://github.com/avaleror/rodeo-cli/issues/175)) ([322288c](https://github.com/avaleror/rodeo-cli/commit/322288c86b74b663b6a3504372f1125583a9dbcd))
* **gcp:** GCP Compute Engine host provider (F4b) ([bafb50a](https://github.com/avaleror/rodeo-cli/commit/bafb50a957a189e2cc7ccf3636615e98ecd7cbc6))
* **gcp:** GCP host provider, destroying only your own deployment (F4b, [#175](https://github.com/avaleror/rodeo-cli/issues/175)) ([7e69b5d](https://github.com/avaleror/rodeo-cli/commit/7e69b5d25520d6612e3907a2c04b6c4bb840eee2))


### Bug Fixes

* **builder:** show the gcp deployment target as GCP (Compute Engine) ([32fc7cd](https://github.com/avaleror/rodeo-cli/commit/32fc7cd4e01b338a1d3db31f82d6a070e0cff924))
* **gcp:** attach a minimal service account so SLES PAYG can register ([380863e](https://github.com/avaleror/rodeo-cli/commit/380863ec29bbb6549737384f89526f307a487eb8))
* **gcp:** find the project from the ADC quota project or gcloud off PATH ([2eaaa1c](https://github.com/avaleror/rodeo-cli/commit/2eaaa1c497c1fbcf13eac89f72407c6c56b49c9d))
* **gcp:** wait for SLES PAYG repo registration before deploying ([61bbb26](https://github.com/avaleror/rodeo-cli/commit/61bbb2675631eff62a5d7b0311d035bf79f981e8))
* **remote:** make rodeo up --target remote work on a new lab ([b62110e](https://github.com/avaleror/rodeo-cli/commit/b62110e35b66a8dcba6ce77163207433a7e0c814))
* **remote:** make rodeo up --target remote work on a new lab ([d6b9db1](https://github.com/avaleror/rodeo-cli/commit/d6b9db10f72a8d870b64ef8fd54cbfbb995a91dc))


### Documentation

* **gcp:** document --target gcp; keep unrelated mcp/runbook edits out of this branch ([f367a82](https://github.com/avaleror/rodeo-cli/commit/f367a829bab9b6d15b49608210d1c6b1dac3a580))


### Build & Release

* **deps:** bump actions/setup-python from 7.0.0 to 7.1.0 in the github-actions group ([3b7ba7f](https://github.com/avaleror/rodeo-cli/commit/3b7ba7fa407209fe2a75d485eab7c2dffaee8044))

## [0.33.0](https://github.com/avaleror/rodeo-cli/compare/v0.32.2...v0.33.0) (2026-11-24)


### Features

* **builder:** close any warning or error message ([f693f6f](https://github.com/avaleror/rodeo-cli/commit/f693f6f49d1177d4a78d3366b86f4cb93da23ec8)), closes [#206](https://github.com/avaleror/rodeo-cli/issues/206)
* **builder:** name the local target and deploy to a KVM host over SSH ([af8e64c](https://github.com/avaleror/rodeo-cli/commit/af8e64c615a48d0f071d1b64646d0c23b73bfbdd))
* **install:** install the latest validated release by default ([a1b723f](https://github.com/avaleror/rodeo-cli/commit/a1b723fb36af4f4c35f5d922ac2c4f5f8e4d9e93))
* **remote:** detach and status for a KVM host deploy ([c08a054](https://github.com/avaleror/rodeo-cli/commit/c08a054102a6fa9ac123b69aa6d96db02fde6139))


### Bug Fixes

* **tests:** label the deployment targets in the builder e2e test ([ba28f55](https://github.com/avaleror/rodeo-cli/commit/ba28f55b696ee57555a4f451873f14b67b7eb385))


### Documentation

* **smlm-workshop:** drop the outdated "bump ref" comment ([58e2ce8](https://github.com/avaleror/rodeo-cli/commit/58e2ce8992dd094a677891f987d560112975b8ac))

## [0.32.2](https://github.com/avaleror/rodeo-cli/compare/v0.32.1...v0.32.2) (2026-11-23)


### Bug Fixes

* **aws:** create the remote log before tailing it ([b5df6ea](https://github.com/avaleror/rodeo-cli/commit/b5df6eae1b4d014f367b4b377b10e146c297f386))
* **aws:** the host adds the profile's custom/ and checks/ to a shipped plan ([838d1c8](https://github.com/avaleror/rodeo-cli/commit/838d1c87e028cee8acc7d9b1b73071bfec712bee))
* **virt-workshop:** check 3 finds the image by its display name ([a866d48](https://github.com/avaleror/rodeo-cli/commit/a866d4818f88cc48ca4728faaf7e75ecd9ad3201))

## [0.32.1](https://github.com/avaleror/rodeo-cli/compare/v0.32.0...v0.32.1) (2026-11-23)


### Bug Fixes

* **success:** show the public IP as the external URL on EC2 ([41bb71c](https://github.com/avaleror/rodeo-cli/commit/41bb71cdfca67906f1d8a28bfa3d592a58a2d374))

## [0.32.0](https://github.com/avaleror/rodeo-cli/compare/v0.31.0...v0.32.0) (2026-11-22)


### Features

* **agents:** add rodeo agent-setup ([5314ef6](https://github.com/avaleror/rodeo-cli/commit/5314ef6e6818330e314a06010b573415cb7f375a))
* **aws:** detach remote rodeo up and print the pid ([0729ce3](https://github.com/avaleror/rodeo-cli/commit/0729ce36cd23a2641292d52a013d59f922529cd2))
* **events:** persist deploy events per lab ([97a0b99](https://github.com/avaleror/rodeo-cli/commit/97a0b992c89a17916697e02b83a54780f89e4352))
* **plan:** add --output json without secrets ([b5f3eb8](https://github.com/avaleror/rodeo-cli/commit/b5f3eb883e586e86f538e130cfc908bb953f1d7b))
* **plugins:** add operation, event, tool and lab-dir hooks ([88299cc](https://github.com/avaleror/rodeo-cli/commit/88299cc8b91683990e0250a2c1ad4bbf6b8dd500))


### Bug Fixes

* **mcp:** stop only rodeo's own processes on SIGTERM ([5049286](https://github.com/avaleror/rodeo-cli/commit/50492868be84d51a07aeeaa4b76920ee1dda8b80))
* **security:** quote plan values in shell commands ([3ff6a18](https://github.com/avaleror/rodeo-cli/commit/3ff6a18530294820fa1eaacaca1505cf9319059d))


## [0.31.0](https://github.com/avaleror/rodeo-cli/compare/v0.30.0...v0.31.0) (2026-11-22)


### ⚠ BREAKING CHANGES

* **security:** every existing lab needs one `rodeo trust` before write commands such as `up` and `deploy` run (teardown works without it); until then `rodeo plan` exits with code 2. Labs rodeo seeds itself from a bundled profile are trusted automatically. Use `rodeo trust --yes` in automation.
* **security:** `-P`/`--paramfile` accepts only allowlisted keys, and each value is checked against its type. `config_dir` and `plan_dir` can no longer be set.
* **security:** each fleet git source needs one approval (`--trust-source`).

### Features

* **builder:** keep the whole deploy log in the UI ([d97b992](https://github.com/avaleror/rodeo-cli/commit/d97b992933e10d91b11de6582ef7c8bdaf869250))
* **fleet:** kvm-hosts lab type, plain KVM hosts with optional dead-man switch ([30b9e8d](https://github.com/avaleror/rodeo-cli/commit/30b9e8d075f1dea600a8c90fa493d47b3c9977c5))


### Bug Fixes

* **ansible:** quote download paths and checksums in shell tasks ([7c74ace](https://github.com/avaleror/rodeo-cli/commit/7c74acea0dc79efe92739ef6f0f81ad321863b59))
* **aws:** refuse a second remote rodeo up while one still runs ([52d2807](https://github.com/avaleror/rodeo-cli/commit/52d28078b395002977740d7b8c67ec8fe368afc5))
* **aws:** ship only the secrets the plan references ([49d79c6](https://github.com/avaleror/rodeo-cli/commit/49d79c6947bd0b9b3707ecf2726894b781c95d3c))
* **aws:** stop the remote rodeo up session from hanging after the host finishes ([90a87d1](https://github.com/avaleror/rodeo-cli/commit/90a87d1051c89649fa8129f4be3510098b8f82d3))
* **aws:** use secrets="off" in remote_up ([4d8073b](https://github.com/avaleror/rodeo-cli/commit/4d8073be08568481b8d95d811b40fcbbd605b1f6))
* **aws:** use secrets="off" when reading the plan for referenced keys ([9311759](https://github.com/avaleror/rodeo-cli/commit/93117591cae63f2de68aa4a7cbefb105daabf872))
* **deploy:** reject unknown phase names ([2488508](https://github.com/avaleror/rodeo-cli/commit/248850817bda8dcc3e95b3e208db144f6d11d5ed))
* **mcp:** kill the process group on timeout and cancel; remove rodeo_logins ([67b2c6c](https://github.com/avaleror/rodeo-cli/commit/67b2c6cd4097632b6940872b69cd95e963e05a9b))
* **mcp:** kill the process group on timeout and on cancel ([836c490](https://github.com/avaleror/rodeo-cli/commit/836c49006a30ab872ff4fdc6ae8a6f0a0d170efd))
* **mcp:** remove rodeo_logins ([a4820b0](https://github.com/avaleror/rodeo-cli/commit/a4820b0c0eeca82771c5181e9afb2ae910f8b9ae))
* reject unknown phase names; correct portal install docs ([6947a18](https://github.com/avaleror/rodeo-cli/commit/6947a182ae0f20dcf933886831e3552f6a255000))
* **security:** allowlist -P keys, derive lab dirs, gate fleet sources and story engines ([84d95a4](https://github.com/avaleror/rodeo-cli/commit/84d95a4319c7ff1f3eb235caf4b4d2da0c91558f))
* **security:** close review round 5 minors ([fb18c6e](https://github.com/avaleror/rodeo-cli/commit/fb18c6efa34b96a03f629361eb0f263821a6ecfd))
* **security:** close symlink and hash-framing gaps, check -P values and libvirt URIs ([d5db483](https://github.com/avaleror/rodeo-cli/commit/d5db483602a83a91978cfbda2c32dfc67a3c9512))
* **security:** gate ??cmd:/??file: behind rodeo trust, sandbox plan templates, key over stdin ([7790f6f](https://github.com/avaleror/rodeo-cli/commit/7790f6f2df61a102a3d177a80b7823f198732d42))
* **security:** lab secrets file only through labfs, fd-relative lab writes, review round 4 ([51f06db](https://github.com/avaleror/rodeo-cli/commit/51f06db35c813e454504addf75415cb4e87db0a3))
* **security:** no symlinks in rodeo-written lab paths, safe lab writes, review round 3 ([492f8c6](https://github.com/avaleror/rodeo-cli/commit/492f8c6f397135c12d3845c4ca7841d023fd5e04))
* **security:** pass plan values to Ansible as unsafe strings ([41b1de6](https://github.com/avaleror/rodeo-cli/commit/41b1de62ebac59f78aa88e70ec6bbd69587beb0c))
* **security:** strict -P values and libvirt URIs, no directory links, fresh workshop clone ([9303c08](https://github.com/avaleror/rodeo-cli/commit/9303c088882f6685899406243012adc79c1c5446))
* **security:** trust labs, not strings; resolve secrets by mode ([b814399](https://github.com/avaleror/rodeo-cli/commit/b814399d130b4035230f2a4613b567938c8a250b))
* **ssh:** refuse a provider.ssh_user that is not a login name ([2d589c2](https://github.com/avaleror/rodeo-cli/commit/2d589c2dc341439abbca80936e4f599ecac3991a))


### Documentation

* **portal:** say what the portal host really installs ([315e6f0](https://github.com/avaleror/rodeo-cli/commit/315e6f0b21899d7d27c602acc1856c60426e75b5))
* **skill:** cover workshop authoring in the rodeo skill ([f6672d0](https://github.com/avaleror/rodeo-cli/commit/f6672d021f12b57505492358c47a5f97336c3302))

## [0.30.0](https://github.com/avaleror/rodeo-cli/compare/v0.29.0...v0.30.0) (2026-11-18)


### Features

* **aws:** generate a new SSH key per lab and delete it with the lab ([04d60ab](https://github.com/avaleror/rodeo-cli/commit/04d60ab6cc6bb63975cadeff826baf1af8371a01))
* **aws:** new SSH key per lab, deleted with the lab ([2329e21](https://github.com/avaleror/rodeo-cli/commit/2329e218662d0717551b32c52b8bbd09f8bfa897))
* **builder:** lab engine in levels, and lab-in-a-box with create, mo… ([03c46a3](https://github.com/avaleror/rodeo-cli/commit/03c46a3b4af1ac4746980ead81e43e6186a59062))
* **builder:** lab engine in levels, and lab-in-a-box with create, modify and example labs ([a1c4d1d](https://github.com/avaleror/rodeo-cli/commit/a1c4d1db6ce2e2cf823c4ec209f92eaafc4f022a))
* **builder:** rodeo-cli's own engines under one native card, with a Base profile choice listing every bundled profile of the engine's type and its size; the engines API answers bases ([e01862a](https://github.com/avaleror/rodeo-cli/commit/e01862ab11664de946e55ec05cbc1caf63cbfa5c))
* **builder:** the builder serves the Settings page itself on its own address and port, over HTTPS off loopback with a certificate signed by its own CA or --tls-cert/--tls-key; logins are checked by rodeo itself (bcrypt, APR1-MD5 accepted and moved to bcrypt on a password change) and managed with rodeo logins add|remove|list; the Apache CGI Settings page, its helper, sudoers rule and the htpasswd tool dependency go, install.sh removes the former page ([2803f5f](https://github.com/avaleror/rodeo-cli/commit/2803f5f9a01ddf56b27343c8e25bc04f5c2d1e9f))
* Dev ([4f36643](https://github.com/avaleror/rodeo-cli/commit/4f366431a7b6ec954141bbaa9f110a6eeadf9994))
* **lab-in-a-box:** speak the lab 3.0 image fields instead of the one… ([80324a8](https://github.com/avaleror/rodeo-cli/commit/80324a86809d5a0ffb814009a65a3621112ea75c))
* **lab-in-a-box:** speak the lab 3.0 image fields instead of the ones it migrates away ([9cb9324](https://github.com/avaleror/rodeo-cli/commit/9cb9324ee5e4d5a3f89e6f9b53ee2aaf02d4df2f))
* **mcp:** serve rodeo to MCP clients over stdio ([fe30a38](https://github.com/avaleror/rodeo-cli/commit/fe30a38989240d3e2ffb4d78f104604016f74b84))
* **mcp:** serve rodeo to MCP clients over stdio ([82247ea](https://github.com/avaleror/rodeo-cli/commit/82247ea139bd693d3c33716b594729c644894cf9))
* **profiles:** rename virt-workshop-aws to virt-workshop ([8e236a8](https://github.com/avaleror/rodeo-cli/commit/8e236a8b094954c40987e1d8235023e6dcba18c1))
* **profiles:** rename virt-workshop-aws to virt-workshop ([b739b38](https://github.com/avaleror/rodeo-cli/commit/b739b389ee61d54122246fa0d9d2ddbc77300e11))


### Bug Fixes

* /aws validate test env ([4453d4e](https://github.com/avaleror/rodeo-cli/commit/4453d4e8ef311c2cd0d7875d3abfa4b985846a55))
* **builder:** an example opens in the embedded lab-builder, and the fixture that says where an example comes from ([39fdf54](https://github.com/avaleror/rodeo-cli/commit/39fdf54320de9a99ac3768758256a839e5b0cdca))
* **builder:** fixed Common Names in the builder's CA and server certificate ([250d1d5](https://github.com/avaleror/rodeo-cli/commit/250d1d5e36de12128b8007dae106cff5da12be26))
* **builder:** star only the example labs a lab-in-a-box release ships, and restart the builder on self-update ([0c38754](https://github.com/avaleror/rodeo-cli/commit/0c38754c2dd3f703c2cee353dcc33deb6d55d16a))
* **self-update:** restart the Rodeo Builder service, and build the docs page with the package installed ([10fef9b](https://github.com/avaleror/rodeo-cli/commit/10fef9bb404fef2e83c126a8870a4cda38bef2db))
* **tests:** pin the EC2 probe in the aws provider happy-path test ([adc6a40](https://github.com/avaleror/rodeo-cli/commit/adc6a4003b206a7004c1b5bc34d8ffb92c5a10c2))
* **tests:** pin the EC2 probe in the aws provider happy-path test ([794d0ea](https://github.com/avaleror/rodeo-cli/commit/794d0ead03b8739d0d51ed6c77f89a5ca10d3b60))
* **tests:** pin the EC2 probe in the aws provider validation test ([799569b](https://github.com/avaleror/rodeo-cli/commit/799569b867c49d7708c4032d34de625276754539))


### Documentation

* **changelog:** drop duplicate 0.29.0 entry ([90e0a5e](https://github.com/avaleror/rodeo-cli/commit/90e0a5eec4b131eeeb7f53a3f6ff4c665b6f333e))
* **changelog:** drop duplicate 0.29.0 entry for [#157](https://github.com/avaleror/rodeo-cli/issues/157)'s merge commit ([af9f417](https://github.com/avaleror/rodeo-cli/commit/af9f41749335e2674feff668e0af622878430726))

## [0.29.0](https://github.com/avaleror/rodeo-cli/compare/v0.28.1...v0.29.0) (2026-11-12)


### Features

* **rancher:** create downstream clusters in parallel ([eba1472](https://github.com/avaleror/rodeo-cli/commit/eba1472b56ba52e5af27a6ada2c30456a6fd34ea))
* **rancher:** pre-load downstream node images during the CAPI wait ([69dd2e9](https://github.com/avaleror/rodeo-cli/commit/69dd2e9f841a2429959a63c4c16911de7f4531aa))


### Bug Fixes

* **aws:** capacity probe works before a custom key pair exists ([d916a94](https://github.com/avaleror/rodeo-cli/commit/d916a94504cd1542da1b2d91ae79e3c24d628508))
* **aws:** single-host labs use the laptop's secrets on the AWS host ([f2d5c7d](https://github.com/avaleror/rodeo-cli/commit/f2d5c7d03c6dad606332fd14433fea1260c331bd))
* **rancher:** install iptables on downstream nodes ([efd5978](https://github.com/avaleror/rodeo-cli/commit/efd597808ebf4c18c6bab9f18bd66a59f17581c0))
* **rancher:** never render fleet's gitrepo migration hook ([72ca193](https://github.com/avaleror/rodeo-cli/commit/72ca19379d8ab3bb47e638a01a8e55bea0858320))
* **rancher:** start Rancher with its final server-url ([059882c](https://github.com/avaleror/rodeo-cli/commit/059882c8d32b639f1e4e716bdec772a79f3694c1))


### Performance

* **aws:** install the KVM stack at boot, galaxy alongside zypper ([def0c2c](https://github.com/avaleror/rodeo-cli/commit/def0c2c4fab5db71a8b07310fd5b243f8af5fc0d))
* **rancher-test:** 8 vCPU for Rancher, 4 for the RKE2 node ([7fb86a7](https://github.com/avaleror/rodeo-cli/commit/7fb86a756bffb5728199896d950ee38c790bc853))
* **rancher:** rancher-test on AWS under 12 minutes ([50aff33](https://github.com/avaleror/rodeo-cli/commit/50aff3330f93958248a9a0df8c752452c6c569cc))
* **rancher:** register each cluster as soon as it is ready ([c9e8ef1](https://github.com/avaleror/rodeo-cli/commit/c9e8ef19ebe8fc3e0ccedb20c5813890ad050feb))

## [0.28.1](https://github.com/avaleror/rodeo-cli/compare/v0.28.0...v0.28.1) (2026-11-11)


### Bug Fixes

* **telco:** an empty telco: block keeps the built-in defaults ([bfe823d](https://github.com/avaleror/rodeo-cli/commit/bfe823dbaa1e9a3a597e2c4047765625657d5cf2))
* **telco:** an empty telco: block keeps the built-in defaults ([240f2ca](https://github.com/avaleror/rodeo-cli/commit/240f2ca08392181ab672e0702aa21f0b74779bce))

## [0.28.0](https://github.com/avaleror/rodeo-cli/compare/v0.27.0...v0.28.0) (2026-11-11)


### Features

* **telco:** site-co-01 on three hosts in the built-in topology ([d18768a](https://github.com/avaleror/rodeo-cli/commit/d18768ad0f5a18aced6d94891d27ab7f66e913a7))
* **telco:** site-co-01 on three hosts in the built-in topology ([e760851](https://github.com/avaleror/rodeo-cli/commit/e760851217a1c2f0d19b764d4404f0e059e0f81f))

## [0.27.0](https://github.com/avaleror/rodeo-cli/compare/v0.26.0...v0.27.0) (2026-11-11)


### Features

* /builder credentials ([cb9b310](https://github.com/avaleror/rodeo-cli/commit/cb9b3100a679fca63235ca09fe781c6852cdfb0d))
* /builder layout ([48863f5](https://github.com/avaleror/rodeo-cli/commit/48863f5a44b3e8276593a7cd56f3d052c2c94bb0))
* /builder settings page ([5946e31](https://github.com/avaleror/rodeo-cli/commit/5946e319e24a3c4b14496ce5ac4496bd9325914b))
* /builder start from workshop ([860ccb3](https://github.com/avaleror/rodeo-cli/commit/860ccb3a6e6177b9ab3d01a8604bc0a2119e4330))
* /builder story editor ([0feb03b](https://github.com/avaleror/rodeo-cli/commit/0feb03bec008bfc10fd93797ce93035c52e21871))
* **builder:** a lab brought back keeps no credential (??placeholders in operator_secrets) and links its literal node names and addresses ([f0a45ac](https://github.com/avaleror/rodeo-cli/commit/f0a45ac0e048aad58ab5cb00d3df8917d975eaab))
* **builder:** a lab brought back keeps no credential (??placeholders… ([e6a2edd](https://github.com/avaleror/rodeo-cli/commit/e6a2edd26732d203c87f86bccd2d088a253855f8))
* **builder:** a new chapter's needs are an autocomplete field that takes new tags ([0f8d8dc](https://github.com/avaleror/rodeo-cli/commit/0f8d8dc4d362dd785c582a486146020487161349))
* **builder:** a quieter chapter library ([6e8e215](https://github.com/avaleror/rodeo-cli/commit/6e8e215a62374196e1cd9565345598514d69cb34))
* **builder:** a quieter chapter library ([301c727](https://github.com/avaleror/rodeo-cli/commit/301c727ef8063caa9c768e0b252563aeb150564d))
* **builder:** a Story mark that asks for the story's name only once, story ids and Don't translate instead of variant and Invariant, one story for the whole rodeo on request ([3ed67c9](https://github.com/avaleror/rodeo-cli/commit/3ed67c9289343ec362d1f89df9bd1471adf5d4e5))
* **builder:** ask for a reload after a builder restart, "Validate" button, zip file list on click ([225e483](https://github.com/avaleror/rodeo-cli/commit/225e483d471cdbedfdb5b93b50409fe92e1bfe5f))
* **builder:** deploy and stored credentials on an exposed builder after a login ([c6651ee](https://github.com/avaleror/rodeo-cli/commit/c6651eeec5b0fdf536c58e69e84690e4f983ffda))
* **builder:** encrypted credential store, one password per credential ([bc3eb0b](https://github.com/avaleror/rodeo-cli/commit/bc3eb0b99b02e1f80e290654f08a95567f92ed15))
* **builder:** engines, deployment targets and instructions formats from the registered ones, not fixed lists ([17c83e5](https://github.com/avaleror/rodeo-cli/commit/17c83e531351dd18cc31fccf9a5c32dfa7f4f100))
* **builder:** header buttons show a note on what they do that stays … ([116c651](https://github.com/avaleror/rodeo-cli/commit/116c651a5f697f2fb98880566eae0ba06eeead52))
* **builder:** header buttons show a note on what they do that stays while the pointer is on them ([60e1f1f](https://github.com/avaleror/rodeo-cli/commit/60e1f1f4125daba2e90599e04128a7c861e905c9))
* **builder:** list secrets.yaml keys in Settings and use them in the deploy dialog by reference ([ac11a81](https://github.com/avaleror/rodeo-cli/commit/ac11a81c94afbc0471b6ff7ce8862c79d4bf0227))
* **builder:** multiple features related to the builder UI ([3c8db6b](https://github.com/avaleror/rodeo-cli/commit/3c8db6b8a729917c2f19b5242a0e9abffae366c2))
* **builder:** name the user menu entry and its dialog "Settings" ([0ff7436](https://github.com/avaleror/rodeo-cli/commit/0ff74361f3f28b56eb18416e8257ed255804836b))
* **builder:** one download choice, only the rodeo's languages plus a new-language dialog, plain story and instructions-source settings, engine keys from stored credentials, loading note ([8d6c254](https://github.com/avaleror/rodeo-cli/commit/8d6c254ffe5702c8f77f75c0cd69ad6a43f596c9))
* **builder:** publish puts each translation in its language branch w… ([b88b88e](https://github.com/avaleror/rodeo-cli/commit/b88b88e963851ea863dd50c78259859b34c0bdae))
* **builder:** publish puts each translation in its language branch with a workflow offering main's changes, and a catalog rodeo's import reads its language branches ([92f4115](https://github.com/avaleror/rodeo-cli/commit/92f4115ed1409c6f04a95305bb6780dba5677d1f))
* **builder:** render the story preview as Markdown or HTML ([81de866](https://github.com/avaleror/rodeo-cli/commit/81de86691da3b70abfffecfb7426f2672933a140))
* **builder:** resizable columns, separate sections, compact engine cards ([de45263](https://github.com/avaleror/rodeo-cli/commit/de452634296130401bde9f981e73713b149e99e7))
* **builder:** setext headings and GitHub alert callouts in the story preview ([600b7b7](https://github.com/avaleror/rodeo-cli/commit/600b7b73f2f205d75ece3ddc06bbaf950d31c9d1))
* **builder:** Settings page for credentials behind a web server logi… ([715c407](https://github.com/avaleror/rodeo-cli/commit/715c40773ef264da22bd63eb48a903d5a8d24ca6))
* **builder:** Settings page for credentials behind a web server login, with other engines' credentials listed and usable ([3834d84](https://github.com/avaleror/rodeo-cli/commit/3834d84658961bc1f3cb18472aeba91d55c5a55e))
* **builder:** Settings with stored credentials and "Use stored" in the deploy dialog ([752d029](https://github.com/avaleror/rodeo-cli/commit/752d0295825f890995c42c8145ef0ba4efb08066))
* **builder:** start from a whole workshop in its own section, apart from the chapter library; catalog rodeos fetched on demand with their plan, lab and translations ([fe97acd](https://github.com/avaleror/rodeo-cli/commit/fe97acd753cc53cdb51d5db15cc0892effdfc999))
* **builder:** story editor source and preview side by side, scrolling together ([5dd991c](https://github.com/avaleror/rodeo-cli/commit/5dd991c694a5dbad874a411fd7d8e340af0a126e))
* **builder:** SUSE Virtualization Rodeo chapters in the library, pinned to a commit; chapter sources may pin a commit id, sit at the repository root and come without engine and profile (chapters only) ([2b1c751](https://github.com/avaleror/rodeo-cli/commit/2b1c75189ddf07c416b2a603145af66cb5d052cd))
* **builder:** the loading note says why the page can't start and which calls it waits for; lab-in-a-box catalogue and schema read once per checkout ([0e460f5](https://github.com/avaleror/rodeo-cli/commit/0e460f5890360bfd8d86d0877fa03addea68d1ec))
* **builder:** user menu always shown, Settings disabled with the reason where credentials cannot be stored ([310ffa9](https://github.com/avaleror/rodeo-cli/commit/310ffa90a74627803641a457ea3aa937eea6da9a))
* **builder:** user menu in the header with Manage credentials and the builder's user ([ca15d6a](https://github.com/avaleror/rodeo-cli/commit/ca15d6a5816e79f0b050af8cf2a3fcf90df65c90))
* **content:** install the content's checks/ for every user of the ho… ([24552e6](https://github.com/avaleror/rodeo-cli/commit/24552e6568154daaf099fbedd47a78d68244777b))
* **content:** install the content's checks/ for every user of the host and run its custom/scripts/ after the lab is up ([93e146f](https://github.com/avaleror/rodeo-cli/commit/93e146fc4e184b45f6735c3a5b2db779191ec6cd))
* **install:** link /etc/rodeo-builder/htpasswd to lab-builder's logi… ([520149a](https://github.com/avaleror/rodeo-cli/commit/520149a498d3f9f7326e44aae3fb74a89ff05ea4))
* **install:** link /etc/rodeo-builder/htpasswd to lab-builder's login file, creating it when missing ([4d922c2](https://github.com/avaleror/rodeo-cli/commit/4d922c2ca260d68cfe3f65d68c976894f4ad467b))
* **install:** run the Rodeo Builder as a systemd service on every in… ([ceda4f1](https://github.com/avaleror/rodeo-cli/commit/ceda4f178e82f0458651258e5a8a40eeebcf1bed))
* **install:** run the Rodeo Builder as a systemd service on every interface by default (--no-builder, --builder-host); builder on 0.0.0.0 answers to the host's own names; Settings page in both roles ([7da8bf1](https://github.com/avaleror/rodeo-cli/commit/7da8bf145870ca08e7e5e2295dc22aa7f294f5dc))
* **lab-in-a-box:** an imported lab is checked against lab-in-a-box's schema, in the builder and in rodeo new --from-lab-json ([c69f33f](https://github.com/avaleror/rodeo-cli/commit/c69f33ffe20b62494d32e5b4e44e25463fe7d90c))
* **lab-in-a-box:** an imported lab is checked against lab-in-a-box's… ([93ca0b1](https://github.com/avaleror/rodeo-cli/commit/93ca0b17d854aab381225aaeadb6506eedae86de))
* **lab-in-a-box:** plan carries the lab-in-a-box lab (lab_in_a_box.l… ([e1e8a6c](https://github.com/avaleror/rodeo-cli/commit/e1e8a6cdde44ace363af01802ea8ea4ca3459a7c))
* **lab-in-a-box:** plan carries the lab-in-a-box lab (lab_in_a_box.lab), the builder sends it to the lab-builder and keeps the workshop when it comes back ([02909b1](https://github.com/avaleror/rodeo-cli/commit/02909b1dfbcb720c16bdee705cff22bdae599380))
* **lab-in-a-box:** rodeo new --from-lab-json makes a rodeo from an e… ([eb0857c](https://github.com/avaleror/rodeo-cli/commit/eb0857ce11b619fad5233d3234afe9eaf70b30d4))
* **lab-in-a-box:** rodeo new --from-lab-json makes a rodeo from an existing lab, the builder lists the lab's nodes and clusters ([39d0dd4](https://github.com/avaleror/rodeo-cli/commit/39d0dd48d5e8239a85666dce8312d48c30cc5a50))
* **story:** rodeo story check compares a content repo's language branches with its source, content: takes the story.language branch and    warns when it is behind ([3a58cb1](https://github.com/avaleror/rodeo-cli/commit/3a58cb118d5b2b4bd3fe686fa45f970a1d233f72))
* **suse-telco:** SUSE Telco Cloud 3.7 profile and engine ([1ecb16d](https://github.com/avaleror/rodeo-cli/commit/1ecb16da37770f884230353333652898fe9f731b))
* **telco:** mirror the site console repo into Gitea on mgmt ([f9a0b42](https://github.com/avaleror/rodeo-cli/commit/f9a0b42715887f24b7d57c1e6df8d2194caf07bc))


### Bug Fixes

* **builder:** builders started together fetch lab-in-a-box one at a time ([417a286](https://github.com/avaleror/rodeo-cli/commit/417a2868e645a75cb543eadb00c9fe56598cd546))
* **builder:** lab-in-a-box panel opens on Embed here, Provides lists … ([8f39c5f](https://github.com/avaleror/rodeo-cli/commit/8f39c5f70e309de488d1b5c00e463155fa04cabb))
* **builder:** lab-in-a-box panel opens on Embed here, Provides lists the whole catalogue, no upload in Embed ([a8ac582](https://github.com/avaleror/rodeo-cli/commit/a8ac582b6da34ee785f5ae504590e3dc3f38868e))
* **builder:** story editor Cancel and Ctrl+Z, "Edit" button, editor above the library ([19ec9a7](https://github.com/avaleror/rodeo-cli/commit/19ec9a7435fe5c71663fa67cf9fe38e3e6b693e5))
* **content:** rodeo clean removes the plan's installed checks, rodeo … ([86f6dd8](https://github.com/avaleror/rodeo-cli/commit/86f6dd836bea4b6656dfb45e21d8b2387e3709cd))
* **content:** rodeo clean removes the plan's installed checks, rodeo up skips content scripts the profile already ran ([1b8f79d](https://github.com/avaleror/rodeo-cli/commit/1b8f79da697d4d8f435a7facb43909de87048aca))
* **telco:** install open-iscsi and enable iscsid in site images ([d4e1956](https://github.com/avaleror/rodeo-cli/commit/d4e1956799fa098c27b45fc530a233fabc6671dc))


### Documentation

* add an agent skill for driving rodeo from Claude Code and other AI agents ([5264c13](https://github.com/avaleror/rodeo-cli/commit/5264c1396d5f355ee1f527455048d3c7bf10a05b))
* add an agent skill for driving rodeo from Claude Code and other AI agents ([833d1d1](https://github.com/avaleror/rodeo-cli/commit/833d1d16e3e63655c8b5b0a3d415d714241e4b5d))
* add Open Graph tags and a social card for link previews ([3347d3b](https://github.com/avaleror/rodeo-cli/commit/3347d3bf8ff688075a70fd270a9f9fcaeb0d9fe9))
* add Open Graph tags and a social card for link previews ([e67cf2d](https://github.com/avaleror/rodeo-cli/commit/e67cf2df9df5f6f833565563133722fc22ad1e1c))
* add step-by-step guide for deploying to AWS from a Mac ([d12184e](https://github.com/avaleror/rodeo-cli/commit/d12184eb224df27255d24d68c71a0637c239d4c8))
* add step-by-step guide for deploying to AWS from a Mac ([29bfdde](https://github.com/avaleror/rodeo-cli/commit/29bfdde738a91ec4519b33bb4e7abfd6c3485c95))
* Saving release notes ([ad2d57a](https://github.com/avaleror/rodeo-cli/commit/ad2d57a711f8566da96d11621aad099b2a9c0e35))
* **telco:** base image staging on --target aws ([b59427b](https://github.com/avaleror/rodeo-cli/commit/b59427bb837729a7acde9ebc8e67e94964706cbf))

## [0.26.0](https://github.com/avaleror/rodeo-cli/compare/v0.25.4...v0.26.0) (2026-10-23)


### Features

* builder fonts deploy ([d1d1808](https://github.com/avaleror/rodeo-cli/commit/d1d1808cf6cbe931f30133da4c26fd9a5904e31d))
* builder rmstory ([92f50fd](https://github.com/avaleror/rodeo-cli/commit/92f50fdacb48a91c3658b33cc08c72f381121120))
* **builder:** deploy a rodeo from the page without saving it ([776207d](https://github.com/avaleror/rodeo-cli/commit/776207d573bb03e99db8dc9827d0265ea2b5eb90))
* **builder:** import a workshop by URL into the chapter library ([bc45b02](https://github.com/avaleror/rodeo-cli/commit/bc45b02efce731ad63908ddf8b9ab1847301283e))
* **builder:** list catalog rodeos' chapters next to chapter_sources.… ([8ea43fc](https://github.com/avaleror/rodeo-cli/commit/8ea43fce25d321da2db5a725a876c85108b992b5))
* **builder:** list catalog rodeos' chapters next to chapter_sources.yaml ([dea959a](https://github.com/avaleror/rodeo-cli/commit/dea959a6bb0d5e9c3022dbf204591f7a7dd65309))
* **builder:** new story — retell the rodeo's chapters about a theme ([7b8cc86](https://github.com/avaleror/rodeo-cli/commit/7b8cc864195bf28668bd7095a756215f2bdb3fad))
* **builder:** publish a rodeo to GitHub with the user's own login ([7805160](https://github.com/avaleror/rodeo-cli/commit/78051608dc915f10af4acd8dbc84762a7363fda2))
* **builder:** rmstory on the live builder — translations, rmstory ch… ([2353a19](https://github.com/avaleror/rodeo-cli/commit/2353a194f2a059c5719b2e11f08c8cc632cfb219))
* **builder:** rmstory on the live builder — translations, rmstory check, chapter drafts ([a7f5e19](https://github.com/avaleror/rodeo-cli/commit/a7f5e19b7e8ef9a454eb063edf827264a71cebca))
* **builder:** rodeo builder runs lab-in-a-box's dynamic lab-builder … ([bf45a79](https://github.com/avaleror/rodeo-cli/commit/bf45a79279055c59f0b7930446ef54dfab34f3d5))
* **builder:** rodeo builder runs lab-in-a-box's dynamic lab-builder next to it ([3b2ccf1](https://github.com/avaleror/rodeo-cli/commit/3b2ccf15ad402ec20e38d11db5add5a4f785ca5e))
* **builder:** ship the page's fonts instead of loading them from Google Fonts ([43330ca](https://github.com/avaleror/rodeo-cli/commit/43330ca12f2a810700ff19dd88c27573d2668fde))
* **catalog:** install published rodeos from their repositories ([6bc32b0](https://github.com/avaleror/rodeo-cli/commit/6bc32b039abc8d7743a277c434baddf8a3546571))
* **content:** keep a lab's instructions apart from its infrastructure ([dadd2dd](https://github.com/avaleror/rodeo-cli/commit/dadd2dd28ec8ecf6330f53ee105b1637a75ba940))
* **fleet:** rodeo fleet up runs a whole workshop in one command ([2b7ae2d](https://github.com/avaleror/rodeo-cli/commit/2b7ae2d0c813b45151bcf4aef0752addaf69b668))
* **fleet:** rodeo fleet up runs a whole workshop in one command ([8f5bfb1](https://github.com/avaleror/rodeo-cli/commit/8f5bfb11a8c32da22a92f3c8b04fefe618b5b939))


### Bug Fixes

* builder labinabox interpreter ([f9a68d4](https://github.com/avaleror/rodeo-cli/commit/f9a68d4031b31baa2fc912d6d251a625de3f5352))
* **builder:** header fits a phone (Download and warnings move to the sticky bar, the wordmark hides below 480px) ([c591662](https://github.com/avaleror/rodeo-cli/commit/c5916628f9715efc42bb18fefe0a6ebb2b652a5f))
* **builder:** imports never follow symlinks, the local lab-builder is opt-in, its hand-back works ([f38978b](https://github.com/avaleror/rodeo-cli/commit/f38978bfcf2a4a94704c90e3fb42df8a41aae216))
* **builder:** imports never follow symlinks, the local lab-builder is opt-in, its hand-back works ([81ed097](https://github.com/avaleror/rodeo-cli/commit/81ed09789837ef9615b7175232a024d8ed20d328))
* **builder:** new story retells only the spans the author tagged as story ([e677011](https://github.com/avaleror/rodeo-cli/commit/e677011493f597816f5eb6343a3655113c70d994))
* **builder:** publish says what a refused token can't do and falls back to the catalog link ([fe124cb](https://github.com/avaleror/rodeo-cli/commit/fe124cb2c92c53e10e5a3768ac700b209354359a))
* **builder:** read lab-in-a-box 1.20+ add-ons without python3.11 on PATH; an empty add-on catalogue is an error ([a3effd6](https://github.com/avaleror/rodeo-cli/commit/a3effd69f0af4cb8a92badcb0faf86b7866b3940))
* **content:** rodeo content apply never follows a symlink out of the repository ([5146e26](https://github.com/avaleror/rodeo-cli/commit/5146e2619fc63c8c31db18f22a855eb9eacff9af))
* **content:** rodeo content apply never follows a symlink out of the repository ([086f87f](https://github.com/avaleror/rodeo-cli/commit/086f87f9e40abbab6f40497245b4edf1cfd2957b))
* **deploy:** stop the running step when a plain-output deploy is inte… ([496b33a](https://github.com/avaleror/rodeo-cli/commit/496b33a0344e7ed8a305e18a8e42a01165b15c0f))
* **deploy:** stop the running step when a plain-output deploy is interrupted ([a09b643](https://github.com/avaleror/rodeo-cli/commit/a09b6439ee28d2b1adbde73e4ed8fa24fedfa79e))
* **lab-in-a-box:** accept the base image download fields lab-in-a-box 1.20+ reads but no longer declares ([96d2410](https://github.com/avaleror/rodeo-cli/commit/96d2410c89dc11be3ebd8b1287042752680a92d1))
* **lab-in-a-box:** accept the base image download fields lab-in-a-box… ([2976c4e](https://github.com/avaleror/rodeo-cli/commit/2976c4ed5e95e731feaadf5cbbcce89ad19addac))

## [0.25.4](https://github.com/avaleror/rodeo-cli/compare/v0.25.3...v0.25.4) (2026-10-16)


### Bug Fixes

* **virt-workshop:** checks point at the VIP fix on an x509 kubeconfig ([#112](https://github.com/avaleror/rodeo-cli/issues/112)) ([00cf222](https://github.com/avaleror/rodeo-cli/commit/00cf222efe35714e7e5a470236c2560e2fb564d5))

## [0.25.3](https://github.com/avaleror/rodeo-cli/compare/v0.25.2...v0.25.3) (2026-10-16)


### Bug Fixes

* **virt-workshop:** student kit so portal students can do the terminal steps ([e876ef3](https://github.com/avaleror/rodeo-cli/commit/e876ef3de9147f530cbb01dab6e32b15b8a928d8))
* **virt-workshop:** student kit so portal students can do the terminal steps ([d48b18c](https://github.com/avaleror/rodeo-cli/commit/d48b18c359c0dafceffe66fe09ad114da32fc110))

## [0.25.2](https://github.com/avaleror/rodeo-cli/compare/v0.25.1...v0.25.2) (2026-10-15)


### Bug Fixes

* **install:** judge a git checkout by its tag, not its stale package metadata ([ea00733](https://github.com/avaleror/rodeo-cli/commit/ea007331910a49faa2083b26aa1eb35f4592d592))
* **install:** judge a git checkout by its tag, not its stale package metadata ([5bde588](https://github.com/avaleror/rodeo-cli/commit/5bde588706e9a884669000aabb095d27a053132b))

## [0.25.1](https://github.com/avaleror/rodeo-cli/compare/v0.25.0...v0.25.1) (2026-10-15)


### Bug Fixes

* **aws:** the AWS host deploys the local plan, not the bundled example ([79b43ae](https://github.com/avaleror/rodeo-cli/commit/79b43aedb71072c9e2579f6d8f04073c0459ffd4))
* **aws:** the AWS host deploys the local plan, not the bundled example ([6ee866b](https://github.com/avaleror/rodeo-cli/commit/6ee866bd1b6151bacf8a61d94270c591298d8514))
* **fleet:** status counts only cacheable phases, so a finished lab no longer reads 6/8 ([8351a10](https://github.com/avaleror/rodeo-cli/commit/8351a1072e7e4dae1101f830eb4d2ec031c8db68))
* **install:** remote hosts install the operator's own release tag, not main ([6c51066](https://github.com/avaleror/rodeo-cli/commit/6c510667d1e170c0fc9078de428c49052fa28b84))
* remote hosts install the operator's release tag; fleet status counts cacheable phases ([6c26799](https://github.com/avaleror/rodeo-cli/commit/6c267995ee5d043143265628fd7445577de59854))

## [0.25.0](https://github.com/avaleror/rodeo-cli/compare/v0.24.0...v0.25.0) (2026-10-09)


### Features

* **builder:** v2 usability fixes — review and download step, undo, d… ([c8ec115](https://github.com/avaleror/rodeo-cli/commit/c8ec1158d05a36dcb5c6ddba431669599ee93f3d))
* **builder:** v2 usability fixes — review and download step, undo, draft autosave, insert cursor, engine banner, tag chip and Alt+T/I/N, toasts above overlays, keyboard and narrow widths ([5e238ca](https://github.com/avaleror/rodeo-cli/commit/5e238ca256e0ad5ce2285228bdc4ea6911afb9cd))


### Bug Fixes

* labinabox local revision ([199eea2](https://github.com/avaleror/rodeo-cli/commit/199eea2adaf9689222d6e937ef90cb2728751857))
* **labinabox:** AWS labs need AWS_SECURITY_GROUP_ID; smlm-workshop AWS variants set a security group and the DNS VM's Ubuntu image ([654dbf9](https://github.com/avaleror/rodeo-cli/commit/654dbf9486d6bf06880d0b7a8267181583f20164))
* **labinabox:** reinstall a local lab-in-a-box checkout when its commit or uncommitted changes differ ([058a6c2](https://github.com/avaleror/rodeo-cli/commit/058a6c28b9ab5e4461170d5a22ee8394042a375c))
* **labinabox:** success panel shows cloud node addresses and no Harve… ([425574e](https://github.com/avaleror/rodeo-cli/commit/425574ee74f59b8d1825fbf49753c35159da4baf))
* **labinabox:** success panel shows cloud node addresses and no Harvester/Rancher logins; export-ami.sh waits for large AMIs ([1f3cc8e](https://github.com/avaleror/rodeo-cli/commit/1f3cc8ed7a99a32ae597f4bba1728710b368a689))
* **smlm-workshop:** generalise.sh runs container shell code over stdin, so the sync check and the scrub actually run ([34e3516](https://github.com/avaleror/rodeo-cli/commit/34e3516be3547bf72a0d60f34d6bf892d00b56f0))
* **story:** refuse story packages without a .sha512; repeat lab-in-a-… ([53ba124](https://github.com/avaleror/rodeo-cli/commit/53ba124266bbe56ce35f7ffc980731fb7bd66df3))
* **story:** refuse story packages without a .sha512; repeat lab-in-a-box's summary when setup_lab.py fails ([df3c4ce](https://github.com/avaleror/rodeo-cli/commit/df3c4cecd952afeb3dc762217d705029e052b57a))

## [0.24.0](https://github.com/avaleror/rodeo-cli/compare/v0.23.0...v0.24.0) (2026-10-09)


### Features

* **aws:** install the AWS CLI for AWS deploys and require working AWS credentials ([d11f5eb](https://github.com/avaleror/rodeo-cli/commit/d11f5eb4a5edad85c11ee4b00dabc261744bce38))
* builder server ([dbeae54](https://github.com/avaleror/rodeo-cli/commit/dbeae543db75bc74ed9320ee2b4f73e9e69f15fe))
* **builder:** live rodeo builder with save to profiles, rodeo new --from-zip, lab-in-a-box catalogue kinds and errors ([bc2f483](https://github.com/avaleror/rodeo-cli/commit/bc2f483003733f4d873cbc8c9e22cc49f71d011b))
* **builder:** missing_addon marks a chapter as work needed ([4da73f6](https://github.com/avaleror/rodeo-cli/commit/4da73f6a95704927b3c49439eb2600ea11c06b37))
* **fleet:** scale down unclaimed labs safely; audit fixes ([#90](https://github.com/avaleror/rodeo-cli/issues/90)) ([fbc5c30](https://github.com/avaleror/rodeo-cli/commit/fbc5c30b242d506a3d7386db50ec0d5099a2ae6e))


### Bug Fixes

* **labinabox:** rerun preflight credits the lab's running VMs; reinstall lab-in-a-box when its source changes ([7a3aa84](https://github.com/avaleror/rodeo-cli/commit/7a3aa84ed4714d17e4392e7355a246fd7ffd3644))
* **smlm-workshop:** generalise.sh counts SCC credentials in the database, failing closed ([4f55001](https://github.com/avaleror/rodeo-cli/commit/4f550012ba1e325e921725198418df8ddb51c4b9))

## [0.23.0](https://github.com/avaleror/rodeo-cli/compare/v0.22.1...v0.23.0) (2026-10-08)


### Features

* **fleet:** remove local leftovers of terminated cloud hosts ([#88](https://github.com/avaleror/rodeo-cli/issues/88)) ([832fe25](https://github.com/avaleror/rodeo-cli/commit/832fe25e824a46a297937df9b065c285e54d8fc7))

## [0.22.1](https://github.com/avaleror/rodeo-cli/compare/v0.22.0...v0.22.1) (2026-10-07)


### Documentation

* review and polish for v0.22 ([#86](https://github.com/avaleror/rodeo-cli/issues/86)) ([b1e2f21](https://github.com/avaleror/rodeo-cli/commit/b1e2f2142c723308f9bf9c283dfeecdf918e7e7b))

## [0.22.0](https://github.com/avaleror/rodeo-cli/compare/v0.21.0...v0.22.0) (2026-10-07)


### Features

* **install:** control-plane install on macOS and any Linux; rodeo refuses local labs it cannot host ([#84](https://github.com/avaleror/rodeo-cli/issues/84)) ([6de7780](https://github.com/avaleror/rodeo-cli/commit/6de778004fbdd5e191e156ce81a49734fd04302a))

## [0.21.0](https://github.com/avaleror/rodeo-cli/compare/v0.20.1...v0.21.0) (2026-10-07)


### Features

* **aws:** dead-man switch on every cloud host rodeo launches (6 h default) ([#83](https://github.com/avaleror/rodeo-cli/issues/83)) ([eb32709](https://github.com/avaleror/rodeo-cli/commit/eb3270955c0435a1f9372a355f6d9cf77470cf10))
* **builder:** static Rodeo Builder web UI, published with the docs ([3fa9418](https://github.com/avaleror/rodeo-cli/commit/3fa9418d765afba05af13f863716c919006cf915))
* Fix/labinabox common sizing ([a6720e2](https://github.com/avaleror/rodeo-cli/commit/a6720e2f69f0a224a3bf62886e5db5b456c8d38d))
* rancher profiles with downstream K3s/RKE2 clusters + AWS without a provider block ([#81](https://github.com/avaleror/rodeo-cli/issues/81)) ([d3ee03d](https://github.com/avaleror/rodeo-cli/commit/d3ee03d23f2b700d794cd603968ff6724ea48463))


### Bug Fixes

* **builder:** list every workshop's chapters, mark the lab engine, ed… ([de08940](https://github.com/avaleror/rodeo-cli/commit/de089400a15974bd999ed0f1b3d5c828324516bc))
* **builder:** list every workshop's chapters, mark the lab engine, edit plan.yaml ([d55a22f](https://github.com/avaleror/rodeo-cli/commit/d55a22f6e94f4e9383a993d9bf9bad394f956008))
* **smlm-workshop:** size the SMLM server disk for the synced channels (300 GB) ([e0e068c](https://github.com/avaleror/rodeo-cli/commit/e0e068c29cb2eae2a51c1d8af32aa7020ca711c5))
* **up:** --profile wins over the last lab + AWS banner lists only the lab's UIs ([#82](https://github.com/avaleror/rodeo-cli/issues/82)) ([f9a4ae5](https://github.com/avaleror/rodeo-cli/commit/f9a4ae52e6528d96fb78ae6ec3841a3b843e228a))

## [0.20.1](https://github.com/avaleror/rodeo-cli/compare/v0.20.0...v0.20.1) (2026-10-05)


### Bug Fixes

* **portal:** 6-letter workshop code by default, portal-wide wrong-code cap ([#77](https://github.com/avaleror/rodeo-cli/issues/77)) ([d663bed](https://github.com/avaleror/rodeo-cli/commit/d663beddd002bf230debea6c23e6051d4856bdd6))
* **portal:** serve student SSH on its own sshd, never open :22 ([#75](https://github.com/avaleror/rodeo-cli/issues/75)) ([9186577](https://github.com/avaleror/rodeo-cli/commit/9186577989f4537eaebe74ab9daa3be7ac30b0c1))

## [0.20.0](https://github.com/avaleror/rodeo-cli/compare/v0.19.0...v0.20.0) (2026-10-02)


### Features

* **lab-in-a-box:** deploy the latest release by default ([752a477](https://github.com/avaleror/rodeo-cli/commit/752a4771803c55ad86c051f7044eda170ef8743c))
* **lab-in-a-box:** deploy the latest release by default ([1e4c8e7](https://github.com/avaleror/rodeo-cli/commit/1e4c8e78064b881701fe56d521ab69de7c5b1830))

## [0.19.0](https://github.com/avaleror/rodeo-cli/compare/v0.18.0...v0.19.0) (2026-10-02)


### Features

* incorporate lab-in-a-box as an engine, changes to make it easier to test betas,etc.. ([c12188d](https://github.com/avaleror/rodeo-cli/commit/c12188d7644f2a086535940e18655f729d3ec805))


### Bug Fixes

* **fleet:** use run_remote stdin for operator secrets ([f567eb6](https://github.com/avaleror/rodeo-cli/commit/f567eb648e3c8f629cd5290ed1ff43556298f3ce))

## [0.18.0](https://github.com/avaleror/rodeo-cli/compare/v0.17.0...v0.18.0) (2026-10-02)


### Features

* **fleet:** student claim portal (F5) ([#53](https://github.com/avaleror/rodeo-cli/issues/53)) ([e50ff2b](https://github.com/avaleror/rodeo-cli/commit/e50ff2ba8d43afdafaa00141c9c4b25a67e6d704))


### Documentation

* **fleet:** run fleet doctor after deploy on provisioned hosts ([#65](https://github.com/avaleror/rodeo-cli/issues/65)) ([59b58f7](https://github.com/avaleror/rodeo-cli/commit/59b58f7ea6390c7c0c8977de5459eb0123e28798))

## [0.17.0](https://github.com/avaleror/rodeo-cli/compare/v0.16.1...v0.17.0) (2026-10-02)


### Features

* **aws:** auto-manage the security group instead of requiring an operator-supplied one ([787df16](https://github.com/avaleror/rodeo-cli/commit/787df169a12c59077a90e7b3c25b87148d083029))
* bump Harvester 1.8.1 -&gt; 1.8.2, Rancher 2.14.1 -&gt; 2.14.5 (harvester-family only) ([e5ff956](https://github.com/avaleror/rodeo-cli/commit/e5ff95687db65ba04b2b81e172fcd90818d267f4))
* **engine:** actually run custom/scripts/ — documented since config_dir shipped, never executed ([9ae7650](https://github.com/avaleror/rodeo-cli/commit/9ae7650dbae8fc58b75a06f79dd39f3a14a35d16))
* **harvester-aws:** raise guest RAM to 24 GiB/Harvester-node, 16 GiB Rancher ([4a74a79](https://github.com/avaleror/rodeo-cli/commit/4a74a798eb5375ac31080ab4ce52c18101538588))
* new harvester-aws profile — 3-node Harvester+Rancher pre-tuned for AWS ([23683cf](https://github.com/avaleror/rodeo-cli/commit/23683cf4903ef8e0f03489c4962beedb5c6d74f8))
* new virt-workshop-aws profile — pre-lab state for suse-virt-workshop's exercises ([524ad34](https://github.com/avaleror/rodeo-cli/commit/524ad348eaedb50f95224411313ca5acfed4aacb))
* Option A — AWS is a target, not a topology; fix suse-edge TLS regression ([4811e34](https://github.com/avaleror/rodeo-cli/commit/4811e34c74586889deb04b635457571e43e49cf2))
* suse-edge-aws profile — AWS-tuned SUSE Edge 3.6 (Rancher+EIB+4 edge nodes) ([26afd56](https://github.com/avaleror/rodeo-cli/commit/26afd565a513e294e4c42d47484520dd9a51a0f7))
* **suse-edge:** upgrade to SUSE Edge 3.7 ([#54](https://github.com/avaleror/rodeo-cli/issues/54)) ([06f0202](https://github.com/avaleror/rodeo-cli/commit/06f0202eac0f689e60d78eb1ec35df15d02bd7c0))
* virt-workshop-aws-2n — genuine budget tier, 2-node Harvester on m8id.4xlarge ([810546f](https://github.com/avaleror/rodeo-cli/commit/810546fa9c1ee559d73300f7358eb2285d1a08d2))
* **virt-workshop-aws:** pre-create daily-batch-processor for full chapter-4 parity ([8d5e9f2](https://github.com/avaleror/rodeo-cli/commit/8d5e9f27770c5b984aa9cc9439d9b3c7c340efa2))


### Bug Fixes

* **aws:** disk floor is a flat 300GB/Harvester-node, 60GB/Rancher-node, not a pool budget ([6d5e240](https://github.com/avaleror/rodeo-cli/commit/6d5e240907ae87fe688a89a0cceaae7be073b39d))
* **aws:** harvester-2n needs 32 vCPU/128 GiB, not 8/64 — resize to m8id.8xlarge ([aed0368](https://github.com/avaleror/rodeo-cli/commit/aed0368f9d0e8fe97de75156c257529405a75bc9))
* **aws:** harvester-aws must fit m8id.8xlarge too, not m8id.12xlarge ([b2763e5](https://github.com/avaleror/rodeo-cli/commit/b2763e5bddeff31f3ea624867781b06d14605f2c))
* **aws:** managed-SG description used an em dash, which EC2's GroupDescription rejects ([96aca57](https://github.com/avaleror/rodeo-cli/commit/96aca573c7cd8044e81d114ffbeaae790873c751))
* **aws:** NVMe disk floor was per Harvester node, not per pool — 3x overshoot ([192ee1b](https://github.com/avaleror/rodeo-cli/commit/192ee1bd3ad4795a24d6fd5356bb115b8904343b))
* **catalog:** drop the virt-workshop-aws budget tier ([2339d96](https://github.com/avaleror/rodeo-cli/commit/2339d96cc3374f11dbde87750913d19d10fb01c7))
* cluster-registration-url import fails against self-signed Rancher on AWS ([334e986](https://github.com/avaleror/rodeo-cli/commit/334e986b7bc1301bae7294ab76e572ec89713e80))
* **profiles:** propagate mgmt_mac into cfg["vms"][name]["mac"] ([be4ed01](https://github.com/avaleror/rodeo-cli/commit/be4ed019fe55ebe5adae215fbc55cc07a41ad28a))
* **security:** harden NFS export, ISO verification, CI supply chain; add plan ownership ([#56](https://github.com/avaleror/rodeo-cli/issues/56)) ([ffcf5af](https://github.com/avaleror/rodeo-cli/commit/ffcf5af41c001d65fd286275d4e631509066510d))
* seed_lab() verifies its own copy; custom_scripts warns on empty dir ([cd6c95b](https://github.com/avaleror/rodeo-cli/commit/cd6c95b1f3ef613fe2da11625c43d5e97fa1fae2))
* **ssh:** make rodeo ssh host/vm actually authenticate the nested hop ([1d0ab91](https://github.com/avaleror/rodeo-cli/commit/1d0ab91920414e2b8be85abb24d18d46ccd13c03))
* **ssh:** quote remote_cmd across the host/vm nested hop ([91530b9](https://github.com/avaleror/rodeo-cli/commit/91530b9e388fb2af5f9375d164dcc981979879fd))
* **suse-edge:** reconcile the Elemental UI extension after the operator ([#55](https://github.com/avaleror/rodeo-cli/issues/55)) ([64a6d2b](https://github.com/avaleror/rodeo-cli/commit/64a6d2bfcfc4529ed4e4ddbe00f9883ef6ee933f))
* **suse-edge:** repair EIB build pipeline, ISO seeding, and registration config ([1a591dd](https://github.com/avaleror/rodeo-cli/commit/1a591dd699529213c983518870eaf01c7c00db93))
* **suse-edge:** restore elemental/ as the registration config directory ([49d0a56](https://github.com/avaleror/rodeo-cli/commit/49d0a56e30182b3d95b36074318145db85c82867))
* **suse-edge:** sync stale os-files/edge-definition.yaml text in success messages ([13009a2](https://github.com/avaleror/rodeo-cli/commit/13009a2810afba5ea4e575d7b3fd5cb7261d3b11))
* **up:** _infer_lab_profile picks the longest match, not the first ([c64d00d](https://github.com/avaleror/rodeo-cli/commit/c64d00d461242da0aa2246144e92c6253f454dde))
* **up:** hand ~/.rodeo back to the invoking user on AWS deploys too ([252fe7b](https://github.com/avaleror/rodeo-cli/commit/252fe7b6dc478cf3373610c50dd128da48b81601))
* **virt-workshop-aws:** size webserver-prod's boot disk from image virtualSize ([7a74ece](https://github.com/avaleror/rodeo-cli/commit/7a74ece727ea6170fab7277af34e2b4f50d00166))
* **virt-workshop-aws:** switch cached image to Leap-16.0-Minimal-VM Cloud build ([3eb5884](https://github.com/avaleror/rodeo-cli/commit/3eb5884c191556abedb9372f50bb9260ec530b0a))
* **virt-workshop-aws:** sync bundled custom_scripts/checks with suse-virt-workshop ([9dfeb04](https://github.com/avaleror/rodeo-cli/commit/9dfeb04fff31294afe5aa5518a2e5e55d881899f))


### Documentation

* live-validate harvester-aws on m8id.8xlarge — full success ([2e1d9a1](https://github.com/avaleror/rodeo-cli/commit/2e1d9a14a3cba6cb0ebd363fc01304b34e959949))

## [0.16.1](https://github.com/avaleror/rodeo-cli/compare/v0.16.0...v0.16.1) (2026-09-10)


### Bug Fixes

* **engine:** stale libvirt-python availability check inside a single rodeo up run ([2e365a7](https://github.com/avaleror/rodeo-cli/commit/2e365a7aec1d998c9680a213b7e29a5929567d64))


### Documentation

* **roadmap:** check off Phase E live validation ([7e0c39e](https://github.com/avaleror/rodeo-cli/commit/7e0c39e5b25565e7508c4ee0c3f07ac51b5e49bc))

## [0.16.0](https://github.com/avaleror/rodeo-cli/compare/v0.15.0...v0.16.0) (2026-09-10)


### Features

* **aws:** fail closed when a subnet can't give a reachable public IP ([8f55a9d](https://github.com/avaleror/rodeo-cli/commit/8f55a9db2523026ba323b3b117f911448a2d2cb3))
* modular engine ([#48](https://github.com/avaleror/rodeo-cli/issues/48)) ([deff147](https://github.com/avaleror/rodeo-cli/commit/deff147cb65e427eee9e6c64ca0f721317b5bfdc))
* **remote:** --ref to pin (and actually refresh) rodeo-cli on remote hosts ([ac5838e](https://github.com/avaleror/rodeo-cli/commit/ac5838ecfa4fa4d73d130309515bf2621b11d3e4))


### Bug Fixes

* **aws:** default AMI filter matched no images in any region ([05083f9](https://github.com/avaleror/rodeo-cli/commit/05083f902ec3340f6bcc3ede6f1ef38372980680))
* **aws:** default to SLES 16 PAYG — Leap + i7i could never launch ([fff85ac](https://github.com/avaleror/rodeo-cli/commit/fff85ac6630582ce9dac9bedf79d999ed46f8b70))
* **aws:** key-pair fingerprint compare ignored base64 padding ([53d20dc](https://github.com/avaleror/rodeo-cli/commit/53d20dc5267b6c23f9b44426a8ba62a2bba63a08))
* **aws:** remote deploy never applied the aws host context ([50b6253](https://github.com/avaleror/rodeo-cli/commit/50b6253a37921475e6a38b96899e22c1270ceabf))
* **aws:** the [aws] extra needs boto3[crt] for `aws login` credentials ([dd31380](https://github.com/avaleror/rodeo-cli/commit/dd31380c0374caa39fbc555e45ec9aa472112afc))
* **install:** don't abort on BASH_SOURCE when piped through bash ([2cf9b76](https://github.com/avaleror/rodeo-cli/commit/2cf9b769cd418ba3456a536b8189125da61ced81))
* **kvm_host:** NVMe pool never mounted on btrfs roots (SLES 16 / openSUSE) ([e12e8cf](https://github.com/avaleror/rodeo-cli/commit/e12e8cfe34ed3f10f90f0b1679ccf653b4b0d0d0))
* **preflight:** count the NVMe pool kvm_host is about to mount ([5f1221b](https://github.com/avaleror/rodeo-cli/commit/5f1221bbd93e749f9708499901a6e6503c1e5153))

## [0.15.0](https://github.com/avaleror/rodeo-cli/compare/v0.14.2...v0.15.0) (2026-09-09)


### Features

* **aws:** instance tiers, capacity check, NVMe host context, managed SSH ([0b9bd15](https://github.com/avaleror/rodeo-cli/commit/0b9bd150725988593299bf0d21f37166d9a3dc43))
* **cli:** add rodeo install-extensions to reconcile UI extensions post-deploy ([081ad8a](https://github.com/avaleror/rodeo-cli/commit/081ad8a6b2801cc7dde37ec2b660d77a36930b1a))
* **cli:** add rodeo set-password to rotate credentials post-deploy ([8f1ef68](https://github.com/avaleror/rodeo-cli/commit/8f1ef689e1cbbf95c69224e81b9f566cd1e12374))
* **docs:** add rodeo-cli logo (Horseshoe Prompt mark) + favicons ([e6a4c3b](https://github.com/avaleror/rodeo-cli/commit/e6a4c3b5658fb485b093fab0cbd69d3f4c90d9d3))
* **fleet:** F0/F1 — rodeo doctor/status --output json, fleet fan-out over SSH ([9d683a1](https://github.com/avaleror/rodeo-cli/commit/9d683a1840abdab61f1a16a57bb29bc7fedc269b))
* **fleet:** F2 — deploy, retry, and access sheet over OpenSSH ([f911cda](https://github.com/avaleror/rodeo-cli/commit/f911cdaa07b451525ab560a6ddd917ae0f723089))
* **fleet:** F2.1 — rodeo fleet diagnose, failure forensics at scale ([a558c94](https://github.com/avaleror/rodeo-cli/commit/a558c940f6754e1c3873a0ec3f8084b03b57c35e))
* **providers:** AWS host-acquire for Fleet F4a and single-host up --target aws ([486a56a](https://github.com/avaleror/rodeo-cli/commit/486a56a36ba927774ad9afb1d46808e7737ff128))
* **reconcile:** make VM drift reconciliation the default (B2 step 5) ([23f0513](https://github.com/avaleror/rodeo-cli/commit/23f0513e650e84a9756e9ae0e0139365e19679f9))
* **suse-edge:** install the OS Manager (Elemental) Rancher UI extension ([69b3866](https://github.com/avaleror/rodeo-cli/commit/69b38665006346967b9f9e1837d572deeef62717))


### Bug Fixes

* **aws:** IMDSv2 detect, restart exit code, accurate up finish message ([2e6a4da](https://github.com/avaleror/rodeo-cli/commit/2e6a4daa72a577dc7ec147108524ef4c727f4cb2))
* **ci:** pin ruff to 0.15.16, unpinned dep silently broke CI ([cce5e6c](https://github.com/avaleror/rodeo-cli/commit/cce5e6ca023ca216bedd700a68dfb3c766343604))
* **clean:** explicit --refresh default for newer Click ([232079d](https://github.com/avaleror/rodeo-cli/commit/232079d34bba080fcb69c973afed9ead13c93fc3))
* **docs:** give the horseshoe mark real nail holes (4 per branch) ([32628bc](https://github.com/avaleror/rodeo-cli/commit/32628bc18613b3f25a473447a1974d88eb3f67ba))
* **fleet:** scope access URLs to lab.components, add script syntax regression tests ([5abc81a](https://github.com/avaleror/rodeo-cli/commit/5abc81a0b7dbaf75f926db83573d4e4ed7fc6adc))
* **fleet:** treat apply as no_cache when checking lab complete ([44b8906](https://github.com/avaleror/rodeo-cli/commit/44b8906f7f21b9e167dfba3df44ab41a24b8ad73))
* **kvm_host:** auto-correct sudo secure_path on SUSE hosts ([9083f90](https://github.com/avaleror/rodeo-cli/commit/9083f9017c8f1e24026ac06592bc18d0113a41c7))
* **rancher:** clear first-login setting even when password already matches ([33327d6](https://github.com/avaleror/rodeo-cli/commit/33327d6d8238608906ce3f3e4e81dd2598c44cf5))
* **rancher:** reconcile UI extensions for standalone labs too ([4a456d3](https://github.com/avaleror/rodeo-cli/commit/4a456d3c170e3f7c2120a2aee21cf4c281050327))
* **rancher:** restore Harvester UI extension declaration in bundled profiles ([d90c1b1](https://github.com/avaleror/rodeo-cli/commit/d90c1b1656557865891c72596c3212531c5319e8))
* **rancher:** retry Harvester password change, set it regardless of auto-import ([8d4606b](https://github.com/avaleror/rodeo-cli/commit/8d4606bc0e7e18d00e1509b70a7c03213aecee48))
* **secrets:** remove hardcoded fallback passwords, fail loud when missing ([7cd8424](https://github.com/avaleror/rodeo-cli/commit/7cd8424b890fee3a519c376d6745991af197a02c))
* **ssh:** detect an unreadable /root on Python 3.13+, not just &lt;=3.12 ([6296a3a](https://github.com/avaleror/rodeo-cli/commit/6296a3ac7ecaf40c568e137b9bcf123326e8958b))
* **ssh:** handle PermissionError from stat(), not just unreadable files ([abf6509](https://github.com/avaleror/rodeo-cli/commit/abf650971fc5f4bc98a5c516f161a51d879e6497))
* **ssh:** stop nested-VM SSH from silently degrading to a password prompt ([5174222](https://github.com/avaleror/rodeo-cli/commit/5174222ff41b939ab912c6142661972fb4ddbc5e))


### Refactoring

* **ansible:** ansible-lint clean roles, per-node DHCP drift, dedup curl/ssh-key tasks ([8bb5de6](https://github.com/avaleror/rodeo-cli/commit/8bb5de62378c28d83e7f4325359e7d8e58edf141))


### Documentation

* add GitHub Pages site (mkdocs-material, andresvalero.tech design) ([67a97bd](https://github.com/avaleror/rodeo-cli/commit/67a97bd21822ba1978e3dd5fc9cc044c93fac75d))
* add Harvester admin password recovery when the live value is unknown ([10af0c3](https://github.com/avaleror/rodeo-cli/commit/10af0c3e1c197acd6e53f76c38d083c325f9d74d))
* clean up wording across docs and site copy ([8784d73](https://github.com/avaleror/rodeo-cli/commit/8784d736dfce69c11762bd57a9626a3bd1e13746))
* document rancher.ui_extensions and rodeo install-extensions ([e050ab9](https://github.com/avaleror/rodeo-cli/commit/e050ab9cd11431d3749cd948973331adc5555465))
* **examples:** add AWS single-host + fleet live smoke-test checklist for Claude Code ([855ee5f](https://github.com/avaleror/rodeo-cli/commit/855ee5f3ee8c2c4f3b6ddcfc247367805b13763b))
* fix layout — hero font-size bug, dead grid space, uneven card grids ([5a41b3a](https://github.com/avaleror/rodeo-cli/commit/5a41b3aaecd5badee6b7c3f86ae8dfaa2f1b286a))
* **fleet:** add Roadmap subsection for F3 MCP and F4 host-acquire ([d982d61](https://github.com/avaleror/rodeo-cli/commit/d982d615513fcec6f784059f6940fe7da6bc42da))
* **fleet:** F4 host-acquire plan — AWS then GCP then Hetzner ([8fd1ad8](https://github.com/avaleror/rodeo-cli/commit/8fd1ad88803f653b56dcbe2622f60836b9eca301))
* hygiene pass — sync versions, test counts, command reference ([02c1447](https://github.com/avaleror/rodeo-cli/commit/02c1447fd4142e079e71ba8c02ea0c449db66e0c))
* move historical audits under docs/archive/ ([1b3fd93](https://github.com/avaleror/rodeo-cli/commit/1b3fd938fa856e0e04b6037a1f2df603a51a63ef))

## [0.14.2](https://github.com/avaleror/rodeo-cli/compare/v0.14.1...v0.14.2) (2026-07-17)


### Bug Fixes

* **instruqt:** print hostimage checklist on success, correct Save-timing docs ([1eaf7f9](https://github.com/avaleror/rodeo-cli/commit/1eaf7f93be90ab579956f5346f73b2536156f12d))

## [0.14.1](https://github.com/avaleror/rodeo-cli/compare/v0.14.0...v0.14.1) (2026-07-17)


### Bug Fixes

* **instruqt:** open agent ports 15778/15779, fixing console stuck on "Please Wait" ([b4b425e](https://github.com/avaleror/rodeo-cli/commit/b4b425e433e3a723d1504f7051380a5ba78d2b5d))


### Documentation

* **instruqt:** correct stale firewalld-timing guidance ([2099ba4](https://github.com/avaleror/rodeo-cli/commit/2099ba43ce3433c8592568d3585bb6b5a5afa422))
* **instruqt:** document rodeo start-if-needed for attendee instance boot ([45663b2](https://github.com/avaleror/rodeo-cli/commit/45663b25fe159ddd78f416bc60602be7b89070c0))

## [0.14.0](https://github.com/avaleror/rodeo-cli/compare/v0.13.0...v0.14.0) (2026-07-16)


### Features

* **deploy:** opt-in --reconcile for VM memory/vCPU drift ([#38](https://github.com/avaleror/rodeo-cli/issues/38)) ([3887012](https://github.com/avaleror/rodeo-cli/commit/38870122d4c9201a6a461bede3863371df70dc04))
* **sizing:** Instruqt host-aware guest resource presets ([#43](https://github.com/avaleror/rodeo-cli/issues/43)) ([db75772](https://github.com/avaleror/rodeo-cli/commit/db757726d14ac0a7d3abef7093d6deb78e888525))
* **vms:** Instruqt-friendly guest disk cache defaults ([#42](https://github.com/avaleror/rodeo-cli/issues/42)) ([1b18387](https://github.com/avaleror/rodeo-cli/commit/1b1838702442e90e51be6c8f3c8fa7b25e0baff2))


### Bug Fixes

* **config:** fail closed on an unresolved ??key in rancher_tls.email ([49275c9](https://github.com/avaleror/rodeo-cli/commit/49275c98d99f64cef11bb2a27f263f811454495c))
* **deploy:** stop raw tool output from crashing the deploy via Rich markup ([74dca9f](https://github.com/avaleror/rodeo-cli/commit/74dca9fc29cb7ade3c79e9ed5225312740d5cd3a))
* **engine:** fail loud on inventory errors in runner and cluster ([#41](https://github.com/avaleror/rodeo-cli/issues/41)) ([e527fa6](https://github.com/avaleror/rodeo-cli/commit/e527fa64f6f72528ef1498f186bdfbce8a60d4c7))
* **harvester:** bump node disk to 320GB, fix Longhorn stability, neutral domain ([630e1a0](https://github.com/avaleror/rodeo-cli/commit/630e1a0194e9caf2a9fd1fe3beeac99fbaaaa07d))
* **rancher:** correct nonexistent elemental-register Hauler image reference ([615a955](https://github.com/avaleror/rodeo-cli/commit/615a9558e1fe925833ac825c7471118287ed4cec))
* **rancher:** download Leap Micro files via curl, add to hauler with lowercase names ([fe5672f](https://github.com/avaleror/rodeo-cli/commit/fe5672f6025247eefbb8a83e0dc1e545cca4055b))
* **rancher:** drop the redundant "git" arg in the git-in-container wrapper ([ed556fc](https://github.com/avaleror/rodeo-cli/commit/ed556fccab448e83d24c15beac7f2558a940af28))
* **rancher:** grant write:user token scope; fail loud on real repo-create errors ([0165700](https://github.com/avaleror/rodeo-cli/commit/016570081b07a1d2461cf472c382cc0ba430c7f9))
* **rancher:** make _deploy_gitea retry-safe (container name + already-exists) ([a09e29c](https://github.com/avaleror/rodeo-cli/commit/a09e29c2cc5c01a570b8215664db756e81929775))
* **rancher:** pass Helm bootstrapPassword via values file ([#40](https://github.com/avaleror/rodeo-cli/issues/40)) ([bf6f8d1](https://github.com/avaleror/rodeo-cli/commit/bf6f8d177949ba0b73031a20f1d610b06e01bb6e))
* **rancher:** run git via a container on the eib VM instead of zypper install ([efcb6f8](https://github.com/avaleror/rodeo-cli/commit/efcb6f83ce90f9b3d162572a63bc9194ddf65b03))
* **rancher:** wait for hauler-fileserver to actually listen before curling it ([de2732e](https://github.com/avaleror/rodeo-cli/commit/de2732ec8aeb73d16f94191ac860ac04064ae9a0))
* **runner:** skip diskless edge nodes in stream_boot instead of crashing ([3f19250](https://github.com/avaleror/rodeo-cli/commit/3f1925086206a545f9d110f9897b23523b99a008))
* **secrets:** add rancher_vm_password, dedupe init_cmd's own secrets writer ([c0de3f9](https://github.com/avaleror/rodeo-cli/commit/c0de3f9dbc455ab3d3f35bc25e64319e0bda0be8))
* **self-update:** force-fetch tags so a rewritten history can't strand a host ([f77d5bf](https://github.com/avaleror/rodeo-cli/commit/f77d5bf9e4337d2b20c51b41096d2b4524ba9854))
* **suse-edge:** switch edge-node base images from SLE Micro to openSUSE Leap Micro 6.2 ([757af39](https://github.com/avaleror/rodeo-cli/commit/757af396182abced37b97c70ec2ef5e510f653dc))
* **vms:** drop unfixable+unnecessary virt-customize step from eib_image.yml ([48072c3](https://github.com/avaleror/rodeo-cli/commit/48072c30c8193ce96175032c2e780ad6ca4f724b))


### Documentation

* **roadmap:** mark Instruqt builder validation complete ([#39](https://github.com/avaleror/rodeo-cli/issues/39)) ([fba7337](https://github.com/avaleror/rodeo-cli/commit/fba7337cdd56d255b4d87eb37618a0bb35ff28f8))

## [0.13.0](https://github.com/avaleror/rodeo-cli/compare/v0.12.0...v0.13.0) (2026-07-14)


### Features

* **harvester:** bump node sizing to 10 vCPU / 20 GiB memory ([8eab857](https://github.com/avaleror/rodeo-cli/commit/8eab85760e0bfe13cf8eb535c9f67e86850f24dd))
* **install-deps:** add invoking user to the libvirt group ([38b3600](https://github.com/avaleror/rodeo-cli/commit/38b36008dd274496cbacfe0436dc3248c4eb72eb))


### Bug Fixes

* audit quick wins [#6](https://github.com/avaleror/rodeo-cli/issues/6) [#8](https://github.com/avaleror/rodeo-cli/issues/8) [#9](https://github.com/avaleror/rodeo-cli/issues/9) [#10](https://github.com/avaleror/rodeo-cli/issues/10) ([d4d1f3e](https://github.com/avaleror/rodeo-cli/commit/d4d1f3e5467c49b78a93fcbd628516c0cef72847))
* centralize ~/.rodeo path resolution under sudo, fix plan flavor lookup, propagate rancher cancellation ([d099f9b](https://github.com/avaleror/rodeo-cli/commit/d099f9ba9e696a49340814d6e209a44c020b924d))
* **downloads:** use curl -4 --http1.1 for Harvester ISO + PXE artifacts ([e662131](https://github.com/avaleror/rodeo-cli/commit/e662131ecc5c58787a55e6d5d9bbd86614e95239))
* **plan:** flag drift on phases already marked done; document re-run semantics ([b3fae05](https://github.com/avaleror/rodeo-cli/commit/b3fae0500fcfdea2f96d4eee3b64cabef1d7262a))
* **preflight:** skip RAM/disk check on a vms-already-deployed re-run ([03291ba](https://github.com/avaleror/rodeo-cli/commit/03291ba440a05edf0d3c9e40dcf37cf3941f7d16))
* **privilege:** hand ~/.rodeo back to the invoking user after self-escalation ([4bf1002](https://github.com/avaleror/rodeo-cli/commit/4bf10026e88ff7fe84419735fb12e3cc6a0ea3c1))
* **vms:** guard default-network redefinition; plan Phase B2 auto-reconciliation ([de128f8](https://github.com/avaleror/rodeo-cli/commit/de128f8031643ef9d9d54b612dbe91dd0771552f))


### Documentation

* **audit:** log ownership handback follow-up on fix [#1](https://github.com/avaleror/rodeo-cli/issues/1) ([39cc7a6](https://github.com/avaleror/rodeo-cli/commit/39cc7a66512559fa5512cb58649df411424647c3))
* **custom-rodeos:** correct manifests/helm claims to match apply-phase reality ([8b4321a](https://github.com/avaleror/rodeo-cli/commit/8b4321a4700f4d5266de5e551e1bebc73e5da9f8))
* sync contributor docs for audit fix [#7](https://github.com/avaleror/rodeo-cli/issues/7) ([55b85f6](https://github.com/avaleror/rodeo-cli/commit/55b85f6dbcf00948bf64b3dc7b6acb861dfc6efc))

## [0.12.0](https://github.com/avaleror/rodeo-cli/compare/v0.11.8...v0.12.0) (2026-07-10)


### Features

* **rancher:** reconcile declarative Rancher UI extensions to pinned versions ([#34](https://github.com/avaleror/rodeo-cli/issues/34)) ([1f71e3e](https://github.com/avaleror/rodeo-cli/commit/1f71e3e1d396c391183750c409fd3b3c5e92b660))

## [0.11.8](https://github.com/avaleror/rodeo-cli/compare/v0.11.7...v0.11.8) (2026-07-10)


### Bug Fixes

* **clean:** cover OVMF vars, cloud-init ISOs, edge/eib artifacts + temp files ([#32](https://github.com/avaleror/rodeo-cli/issues/32)) ([f9e0ae8](https://github.com/avaleror/rodeo-cli/commit/f9e0ae87a5d548b0560eb68685314690852b9117))

## [0.11.7](https://github.com/avaleror/rodeo-cli/compare/v0.11.6...v0.11.7) (2026-07-09)


### Bug Fixes

* **rancher:** correct auto-import cacerts (served CA) + default auto-import OFF ([#30](https://github.com/avaleror/rodeo-cli/issues/30)) ([6325380](https://github.com/avaleror/rodeo-cli/commit/63253807f425fa784cf840a69c6d1d7b402dc30a))

## [0.11.6](https://github.com/avaleror/rodeo-cli/compare/v0.11.5...v0.11.6) (2026-07-08)


### Bug Fixes

* **vms:** balanced quotes in Leap download task; guard against split_args aborts ([#28](https://github.com/avaleror/rodeo-cli/issues/28)) ([54308c2](https://github.com/avaleror/rodeo-cli/commit/54308c2231ad1fa1db5ec87df8fe8fd9dd31831a))

## [0.11.5](https://github.com/avaleror/rodeo-cli/compare/v0.11.4...v0.11.5) (2026-07-08)


### Bug Fixes

* **apply:** run kubectl under sudo with the node kubeconfig; fix demo manifest ([#25](https://github.com/avaleror/rodeo-cli/issues/25)) ([732d923](https://github.com/avaleror/rodeo-cli/commit/732d92398d39d42bbb801d34a764fd4a684a8a1a))
* **install:** self-heal remote refspec on update, never strand a host ([#26](https://github.com/avaleror/rodeo-cli/issues/26)) ([a5c29b5](https://github.com/avaleror/rodeo-cli/commit/a5c29b53aed974ff4fe88fd2f7d9189c1b217a60))

## [0.11.4](https://github.com/avaleror/rodeo-cli/compare/v0.11.3...v0.11.4) (2026-07-08)


### Bug Fixes

* **clean:** make CLI refresh opt-in, never silently change the version ([#23](https://github.com/avaleror/rodeo-cli/issues/23)) ([d0c278b](https://github.com/avaleror/rodeo-cli/commit/d0c278bb45406ab43a3f7fd27aec26431036335a))
* **profiles:** pin Harvester 1.8.1 explicitly in the test profile ([#22](https://github.com/avaleror/rodeo-cli/issues/22)) ([65a851e](https://github.com/avaleror/rodeo-cli/commit/65a851eaa0d11687ea5d8be9de45746492ccc6cb))
* **vms:** make Leap image downloads resilient to opensuse HTTP/2 flakes ([#21](https://github.com/avaleror/rodeo-cli/issues/21)) ([805132c](https://github.com/avaleror/rodeo-cli/commit/805132cbaa1d9a2b11b95948769349115cb914d8))

## [0.11.3](https://github.com/avaleror/rodeo-cli/compare/v0.11.2...v0.11.3) (2026-07-08)


### Bug Fixes

* **self-update:** guarantee alignment to origin/main, never strand a host ([#20](https://github.com/avaleror/rodeo-cli/issues/20)) ([8082bfe](https://github.com/avaleror/rodeo-cli/commit/8082bfebceb902f49bdf7997be73ecc9dbb36d65))


### Refactoring

* derive edge topology and VM lists from the definition, not hardcoded ([#18](https://github.com/avaleror/rodeo-cli/issues/18)) ([96d59e9](https://github.com/avaleror/rodeo-cli/commit/96d59e902636fbd9bd212e8e7c4205117be63a8e))

## [0.11.2](https://github.com/avaleror/rodeo-cli/compare/v0.11.1...v0.11.2) (2026-07-08)


### Bug Fixes

* **start:** start --all discovers defined VMs, no phantom harvester3 ([#16](https://github.com/avaleror/rodeo-cli/issues/16)) ([6de915f](https://github.com/avaleror/rodeo-cli/commit/6de915fb343fa5984fad53ec0bbf2d93186abdc9))

## [0.11.1](https://github.com/avaleror/rodeo-cli/compare/v0.11.0...v0.11.1) (2026-07-07)


### Bug Fixes

* **kvm_host:** keep DNAT-accept above libvirt guest_input reject ([#11](https://github.com/avaleror/rodeo-cli/issues/11)) ([d4d0f6c](https://github.com/avaleror/rodeo-cli/commit/d4d0f6c96a90e3e7f29c175fed975c3f5506ab47))
* **kvm_host:** re-assert DNAT-accept after libvirt settles in finalise ([#13](https://github.com/avaleror/rodeo-cli/issues/13)) ([3854fc5](https://github.com/avaleror/rodeo-cli/commit/3854fc51bd9baa859b4d3e6019e7580b31bcd0b7))

## [0.11.0](https://github.com/avaleror/rodeo-cli/compare/v0.10.6...v0.11.0) (2026-07-07)


### Features

* default Harvester rodeos to v1.8.1 ([#9](https://github.com/avaleror/rodeo-cli/issues/9)) ([021b298](https://github.com/avaleror/rodeo-cli/commit/021b298922bb32128bb25acd976e9b42b0cf3371))

## [0.10.6](https://github.com/avaleror/rodeo-cli/compare/v0.10.5...v0.10.6) (2026-07-06)


### Build & Release

* automate releases with release-please; drop manual version bumping ([#6](https://github.com/avaleror/rodeo-cli/issues/6)) ([041aa40](https://github.com/avaleror/rodeo-cli/commit/041aa40761d464ec4e552cbe28fcceff351aaa3e))
