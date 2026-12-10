"""Partition-level equivalence comparison and verification primitives.

The equivalence claim is a file-domain claim: "are these two pins on the same
net?" It is checked as a set of pin pairs, never as net names. This module
provides the comparison primitive plus the sensitivity / specificity tests
used to validate the checker itself.
"""

from __future__ import annotations

from dataclasses import dataclass
import itertools


@dataclass(frozen=True)
class Comparison:
    true_positive: int
    false_negative: int
    false_positive: int

    @property
    def precision(self) -> float:
        denom = self.true_positive + self.false_positive
        return 1.0 if denom == 0 else self.true_positive / denom

    @property
    def recall(self) -> float:
        denom = self.true_positive + self.false_negative
        return 1.0 if denom == 0 else self.true_positive / denom

    def to_dict(self) -> dict:
        return {
            "true_positive": self.true_positive,
            "false_negative": self.false_negative,
            "false_positive": self.false_positive,
            "precision": round(self.precision, 6),
            "recall": round(self.recall, 6),
        }


def pairs_from_net_map(net_map: dict[str, str]) -> set[tuple[str, str]]:
    """Build the same-net pin-pair set from a ``pin -> net`` mapping."""
    groups: dict[str, list[str]] = {}
    for pin, net in net_map.items():
        if not net:
            continue  # no-connect pins carry no net
        groups.setdefault(net, []).append(pin)
    pairs: set[tuple[str, str]] = set()
    for pins in groups.values():
        for left, right in itertools.combinations(sorted(pins), 2):
            pairs.add((left, right))
    return pairs


def compare_partitions(expected: set[tuple[str, str]], observed: set[tuple[str, str]]) -> Comparison:
    return Comparison(
        true_positive=len(expected & observed),
        false_negative=len(expected - observed),
        false_positive=len(observed - expected),
    )


def rename_nets(net_map: dict[str, str], prefix: str = "N_") -> dict[str, str]:
    """Invariance transform: rename every named net without changing connectivity.

    Empty net names denote no-connect pins and must stay empty; otherwise the
    transform would invent a spurious net joining all unconnected pins.
    """
    named = {v for v in net_map.values() if v}
    lookup = {net: f"{prefix}{i}" for i, net in enumerate(sorted(named))}
    return {pin: lookup.get(net, net) if net else net for pin, net in net_map.items()}


def inject_open(net_map: dict[str, str], pin: str) -> dict[str, str]:
    """Fault injection: disconnect one pin from its net (open circuit)."""
    result = dict(net_map)
    result[pin] = ""
    return result


def inject_short(net_map: dict[str, str], pin: str, target_net: str) -> dict[str, str]:
    """Fault injection: reassign one pin to a different net (short/bridge)."""
    result = dict(net_map)
    result[pin] = target_net
    return result
