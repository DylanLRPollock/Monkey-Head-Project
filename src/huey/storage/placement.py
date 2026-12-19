"""Plan Honeycomb placement without writing records or choosing host paths."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from math import isfinite


class AccessPriority(StrEnum):
    """Which measured target characteristic should determine preference."""

    QUICK_ACCESS = "quick_access"
    THROUGHPUT = "throughput"


@dataclass(frozen=True, slots=True)
class PlacementRequest:
    """Independent placement requirements for a cell."""

    mutable: bool
    mirrored: bool
    access: AccessPriority


@dataclass(frozen=True, slots=True)
class StorageTarget:
    """A caller-supplied target and its estimated performance.

    A failure domain is a boundary that can fail together, such as a host.
    Immutable support is a declared capability, not verified by this planner.
    """

    name: str
    failure_domain: str
    first_read_ms: float
    sequential_mib_s: float
    supports_immutable: bool = False

    def __post_init__(self) -> None:
        if not self.name.strip() or not self.failure_domain.strip():
            raise ValueError("Target name and failure domain must be nonempty")
        if not isfinite(self.first_read_ms) or self.first_read_ms < 0:
            raise ValueError("First-read latency must be finite and nonnegative")
        if not isfinite(self.sequential_mib_s) or self.sequential_mib_s <= 0:
            raise ValueError("Sequential throughput must be finite and positive")


@dataclass(frozen=True, slots=True)
class PlacementPlan:
    """Ordered candidate targets, primary first; incomplete plans are not usable."""

    request: PlacementRequest
    targets: tuple[StorageTarget, ...]
    missing_copies: int

    @property
    def satisfied(self) -> bool:
        return self.missing_copies == 0


def plan_placement(
    request: PlacementRequest, targets: Iterable[StorageTarget]
) -> PlacementPlan:
    """Rank eligible targets and require distinct failure domains for mirrors.

    Target declarations are supplied by the caller. This does not discover
    drives, check capacity, enforce immutability, or replicate and verify bytes.
    A mirror is not a backup.
    """
    if not isinstance(request.access, AccessPriority):
        raise ValueError("Unknown access priority")
    candidates = tuple(targets)
    if len({target.name for target in candidates}) != len(candidates):
        raise ValueError("Target names must be unique")

    def rank(target: StorageTarget) -> tuple[float, float, str]:
        if request.access == AccessPriority.QUICK_ACCESS:
            return target.first_read_ms, -target.sequential_mib_s, target.name
        return -target.sequential_mib_s, target.first_read_ms, target.name

    copies = 2 if request.mirrored else 1
    chosen: list[StorageTarget] = []
    domains: set[str] = set()
    for target in sorted(candidates, key=rank):
        if not request.mutable and not target.supports_immutable:
            continue
        if target.failure_domain in domains:
            continue
        chosen.append(target)
        domains.add(target.failure_domain)
        if len(chosen) == copies:
            break
    return PlacementPlan(request, tuple(chosen), copies - len(chosen))
