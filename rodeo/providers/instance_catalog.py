"""Cloud instance-size catalog (AWS, GCP): three tiers per lab profile (single-host v1).

Fleet multi-host will reuse the same catalog later. Explicit
``provider.instance_type`` always wins over ``provider.instance_tier``.

Option A: catalog keys are **topology** profile names (``harvester``,
``suse-edge``, …). There is no separate ``*-aws`` catalog entry — AWS is
*where* (``--target aws`` / ``deployment_target: aws``), not a second *what*.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..config import ConfigError

InstanceTier = Literal["budget", "recommended", "performance"]

TIERS: tuple[InstanceTier, ...] = ("budget", "recommended", "performance")


@dataclass(frozen=True)
class InstanceOffer:
    """One pickable EC2 size for a profile."""

    instance_type: str
    label: str
    notes: str


def _cloud_tiers(cloud: str) -> dict[str, dict[InstanceTier, InstanceOffer]]:
    """Profile -> tier -> offer for *cloud*, from each bundled lab's lab.yaml."""
    from ..labseed import BUNDLED_LABS, LAB_META_FILE

    out: dict[str, dict[InstanceTier, InstanceOffer]] = {}
    for lab in BUNDLED_LABS:
        where = f"{lab['folder']}/{LAB_META_FILE}"
        tiers = lab.get(cloud)
        if not isinstance(tiers, dict) or not tiers:
            raise RuntimeError(f"{where}: no {cloud} sizes")
        offers: dict[InstanceTier, InstanceOffer] = {}
        for tier, offer in tiers.items():
            if tier not in TIERS or not isinstance(offer, dict) or not offer.get("instance_type"):
                raise RuntimeError(f"{where}: bad {cloud} tier {tier!r}")
            offers[tier] = InstanceOffer(str(offer["instance_type"]), tier, str(offer.get("notes", "")))
        out[lab["profile"]] = offers
    return out


# Profile -> tier -> offer. Sized for nested KVM (reject tiny types elsewhere).
# Custom / unknown profiles fall back to ``harvester``. A profile may omit a
# tier that has no sensible pick; asking for it is a ConfigError.
AWS_PROFILE_TIERS: dict[str, dict[InstanceTier, InstanceOffer]] = _cloud_tiers("aws")

# GCP (Compute Engine), same tiers. Nested KVM needs an Intel series (C4, N4, N2...).
# budget = N4 + Hyperdisk Balanced (no local SSD: the pool sits on the boot disk, sized by
# the control plane); recommended = C4 -lssd (local NVMe, 375 GiB disks striped into one
# pool); performance = a bigger -lssd shape. Bare metal (c3-*-metal from 192 vCPU, ~$9/h,
# us-central1 / europe-west4 only) is left out for now. Sized like the AWS picks;
# researched 2026-11-24, availability checked in europe-west4 / europe-north1 / us-central1.
GCP_PROFILE_TIERS: dict[str, dict[InstanceTier, InstanceOffer]] = _cloud_tiers("gcp")

_CATALOGS: dict[str, dict[str, dict[InstanceTier, InstanceOffer]]] = {
    "aws": AWS_PROFILE_TIERS,
    "gcp": GCP_PROFILE_TIERS,
}

_DEFAULT_PROFILE_KEY = "harvester"


def _canonical_profile(profile: str) -> str:
    """Normalize a topology profile name for catalog lookup (old names map to new)."""
    from ..labseed import canonical_profile

    return canonical_profile((profile or "").strip(), warn=False) or _DEFAULT_PROFILE_KEY


def normalize_tier(raw: str | None) -> InstanceTier:
    """Parse ``budget|recommended|performance`` (case-insensitive)."""
    if raw is None or str(raw).strip() == "":
        return "recommended"
    key = str(raw).strip().lower()
    if key not in TIERS:
        raise ConfigError(
            f"provider.instance_tier must be one of {list(TIERS)}, got {raw!r}"
        )
    return key  # type: ignore[return-value]


def catalog_for_profile(profile: str, provider: str = "aws") -> dict[InstanceTier, InstanceOffer]:
    """Return the offers for a lab profile (fallback: harvester), in TIERS order."""
    tiers = _CATALOGS.get(str(provider or "aws").lower())
    if tiers is None:
        raise ConfigError(f"no instance catalog for provider {provider!r}")
    name = _canonical_profile(profile)
    return tiers.get(name, tiers[_DEFAULT_PROFILE_KEY])


def offer_for(profile: str, tier: str | InstanceTier, provider: str = "aws") -> InstanceOffer:
    """Resolve one tier to an InstanceOffer for the profile."""
    t = normalize_tier(str(tier))
    catalog = catalog_for_profile(profile, provider)
    if t not in catalog:
        raise ConfigError(
            f"profile {_canonical_profile(profile)!r} has no {t!r} instance tier; "
            f"choose one of {[x for x in TIERS if x in catalog]}"
        )
    return catalog[t]


def resolve_instance_type(
    *,
    profile: str,
    instance_type: str | None = None,
    instance_tier: str | None = None,
    provider: str = "aws",
) -> tuple[str, InstanceTier | None]:
    """Return ``(instance_type, tier_used)``.

    Explicit ``instance_type`` wins (tier_used is None). Otherwise map tier
    (default ``recommended``) through the profile catalog.
    """
    explicit = (instance_type or "").strip()
    if explicit:
        return explicit, None
    tier = normalize_tier(instance_tier)
    return offer_for(profile, tier, provider).instance_type, tier
