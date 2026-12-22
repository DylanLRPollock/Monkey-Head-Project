"""Tests for the Honeycomb placement planner's independent policy axes."""

import unittest

from huey.storage.placement import (
    AccessPriority,
    PlacementRequest,
    StorageTarget,
    plan_placement,
)


class TestHoneycombPlacement(unittest.TestCase):
    def test_quick_access_and_throughput_can_prefer_different_targets(self) -> None:
        quick = StorageTarget("quick", "host-a", 1, 100)
        bulk = StorageTarget("bulk", "host-b", 10, 900)
        options = [bulk, quick]
        quick_plan = plan_placement(
            PlacementRequest(True, False, AccessPriority.QUICK_ACCESS), options
        )
        bulk_plan = plan_placement(
            PlacementRequest(True, False, AccessPriority.THROUGHPUT), options
        )
        self.assertTrue(quick_plan.satisfied)
        self.assertEqual(quick_plan.targets, (quick,))
        self.assertTrue(bulk_plan.satisfied)
        self.assertEqual(bulk_plan.targets, (bulk,))

    def test_mirrored_immutable_record_requires_two_capable_domains(self) -> None:
        unsuitable = StorageTarget("fast", "host-a", 0, 1000)
        primary = StorageTarget("primary", "host-b", 1, 500, True)
        same_host = StorageTarget("same-host", "host-b", 2, 500, True)
        independent = StorageTarget("independent", "host-c", 3, 500, True)
        request = PlacementRequest(False, True, AccessPriority.QUICK_ACCESS)

        partial = plan_placement(request, [unsuitable, primary, same_host])
        self.assertEqual(partial.targets, (primary,))
        self.assertEqual(partial.missing_copies, 1)
        self.assertFalse(partial.satisfied)

        complete = plan_placement(
            request, [independent, same_host, primary, unsuitable]
        )
        self.assertEqual(complete.targets, (primary, independent))
        self.assertTrue(complete.satisfied)

    def test_empty_candidates_report_all_copies_missing(self) -> None:
        request = PlacementRequest(True, True, AccessPriority.THROUGHPUT)
        plan = plan_placement(request, [])
        self.assertEqual(plan.targets, ())
        self.assertEqual(plan.missing_copies, 2)

    def test_equal_targets_get_deterministic_name_tiebreak(self) -> None:
        a = StorageTarget("a", "host-a", 3, 500)
        b = StorageTarget("b", "host-b", 3, 500)
        request = PlacementRequest(True, True, AccessPriority.THROUGHPUT)
        self.assertEqual(plan_placement(request, [b, a]).targets, (a, b))

    def test_duplicate_target_names_are_rejected(self) -> None:
        a = StorageTarget("a", "host-a", 3, 500)
        duplicate = StorageTarget("a", "host-b", 3, 500)
        request = PlacementRequest(True, True, AccessPriority.THROUGHPUT)
        with self.assertRaisesRegex(ValueError, "unique"):
            plan_placement(request, [a, duplicate])

    def test_invalid_target_metadata_is_rejected(self) -> None:
        cases = [
            ("", "host", 1, 100),
            ("disk", " ", 1, 100),
            ("disk", "host", -1, 100),
            ("disk", "host", float("inf"), 100),
            ("disk", "host", 1, 0),
            ("disk", "host", 1, float("nan")),
        ]
        for name, domain, latency, speed in cases:
            with (
                self.subTest(name=name, domain=domain, latency=latency, speed=speed),
                self.assertRaises(ValueError),
            ):
                StorageTarget(name, domain, latency, speed)
