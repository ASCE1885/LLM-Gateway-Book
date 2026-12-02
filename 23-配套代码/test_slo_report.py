import unittest
from dataclasses import replace
import slo_report as s


class SloTests(unittest.TestCase):
    def good(self, **changes):
        base = s.Request("r1", "complete", "gateway", 200,
                         timing=s.Timing(.5, .03, .03, 2))
        return replace(base, **changes)

    def test_content_endpoint_excludes_trailer_wait(self):
        timing = s.measure_content(0, (.5, .53, .56), 2.0, 3)
        self.assertAlmostEqual(timing.ttft_s, .5)
        self.assertAlmostEqual(timing.tpot_s, .03)
        self.assertEqual(timing.e2e_s, 2.0)

    def test_chunks_do_not_become_token_counts(self):
        timing = s.measure_content(0, (1, 2), 2.1, 11)
        self.assertAlmostEqual(timing.tpot_s, .1)
        self.assertEqual(timing.max_gap_s, 1)

    def test_short_output_not_applicable_is_not_zero(self):
        timing = s.measure_content(0, (.5,), .6, 1)
        self.assertIsNone(timing.tpot_s)
        self.assertFalse(timing.tpot_applicable)
        self.assertIsNone(timing.max_gap_s)
        self.assertFalse(timing.gap_applicable)
        self.assertEqual(s.slo_decision(self.good(timing=timing)).state, s.State.GOOD)
        self.assertEqual(s.slo_decision(self.good(timing=replace(timing, ttft_s=3, e2e_s=4))).state, s.State.BAD)

    def test_unknown_scope_and_interruption_do_not_make_tpot(self):
        for kwargs in ({"output_tokens": None}, {"output_tokens": 20, "token_scope_matches": False},
                       {"output_tokens": 20, "complete": False}):
            timing = s.measure_content(0, (1, 2), 3, **kwargs)
            self.assertIsNone(timing.tpot_s)
            self.assertTrue(timing.tpot_applicable)

    def test_empty_content_does_not_invent_first_content(self):
        timing = s.measure_content(0, (), 1, 0)
        self.assertIsNone(timing.ttft_s)
        self.assertIsNone(timing.tpot_s)
        self.assertEqual(s.slo_decision(self.good(outcome="empty_answer", timing=timing)).state, s.State.BAD)

    def test_invalid_measurements_are_rejected(self):
        for args in [(0, (2, 1), 3, 2), (0, (1,), .5, 1), (0, (1,), 2, 0),
                     (0, (1,), 2, -1), (0, (float("nan"),), 2, 1)]:
            with self.assertRaises(ValueError):
                s.measure_content(*args)

    def test_stall_escapes_p99_but_fails_composite(self):
        sample = s.stall_example()
        self.assertEqual(sample["gap_count"], 199)
        self.assertAlmostEqual(sample["tpot_ms"], 44.92462311557789)
        self.assertEqual(sample["p99_gap_ms"], 30)
        self.assertEqual(sample["max_gap_ms"], 3000)
        self.assertEqual(sample["composite_state"], "bad")

    def test_authentication_requires_stage_and_evidence(self):
        caller = self.good(outcome="auth_failed", stage="admission", http_status=401,
                           evidence="caller_credential_invalid")
        self.assertEqual(s.classify(caller).state, s.State.EXCLUDED)
        upstream = replace(caller, stage="upstream", evidence="gateway_upstream_key_expired")
        self.assertEqual(s.classify(upstream).state, s.State.BAD)
        self.assertEqual(s.classify(replace(caller, stage="upstream")).state, s.State.BAD)
        self.assertEqual(s.classify(replace(caller, evidence=None)).state, s.State.BAD)

    def test_quota_scope_is_not_derived_from_429(self):
        outside = self.good(outcome="quota_rejected", stage="admission", http_status=429,
                            evidence="caller_contract_quota_exceeded")
        self.assertEqual(s.classify(outside).state, s.State.EXCLUDED)
        self.assertEqual(s.classify(replace(outside, evidence=None)).state, s.State.BAD)
        limited = replace(outside, outcome="upstream_limited", stage="upstream")
        self.assertEqual(s.classify(limited).state, s.State.BAD)

    def test_policy_scope_is_explicit_and_configurable(self):
        r = self.good(outcome="policy_refused", evidence="expected_policy_denial")
        self.assertEqual(s.classify(r).state, s.State.EXCLUDED)
        self.assertEqual(s.classify(r, s.Contract(exclude_expected_policy=False)).state, s.State.BAD)
        self.assertEqual(s.classify(replace(r, evidence="confirmed_false_positive")).state, s.State.BAD)

    def test_final_delivery_not_http_200_defines_success(self):
        for result in ("stream_interrupted", "truncated", "schema_invalid"):
            with self.subTest(result=result):
                self.assertEqual(s.classify(self.good(outcome=result)).state, s.State.BAD)

    def test_cancellation_and_expired_pending_requests(self):
        r = self.good(outcome="cancelled", evidence="voluntary_before_slo_no_service_failure")
        self.assertEqual(s.classify(r).state, s.State.EXCLUDED)
        self.assertEqual(s.classify(replace(r, deadline_breached=True)).state, s.State.BAD)
        self.assertEqual(s.classify(replace(r, evidence=None)).state, s.State.UNKNOWN)
        self.assertEqual(s.classify(replace(r, evidence="abandoned_due_to_service_failure")).state, s.State.BAD)
        self.assertEqual(s.classify(self.good(outcome="pending")).state, s.State.UNKNOWN)
        self.assertEqual(s.classify(self.good(outcome="pending", deadline_breached=True)).state, s.State.BAD)

    def test_retry_success_counts_one_logical_request(self):
        r = self.good(attempts=3)
        report = s.aggregate([r])
        self.assertEqual(report["good"], 1)
        self.assertEqual(report["total"], 1)
        slow = replace(r, timing=replace(r.timing, ttft_s=3, e2e_s=4))
        self.assertEqual(s.classify(slow).state, s.State.GOOD)
        self.assertEqual(s.slo_decision(slow).state, s.State.BAD)

    def test_cancel_label_cannot_override_already_observed_latency_breach(self):
        r = self.good(outcome="cancelled", evidence="voluntary_before_slo_no_service_failure",
                      timing=s.Timing(3, None, None, 4))
        self.assertEqual(s.classify(r).state, s.State.BAD)
        self.assertEqual(s.slo_decision(r).state, s.State.BAD)
        stats = s.aggregate([r], composite=True)
        self.assertEqual(stats["excluded"], 0)
        self.assertEqual(stats["included_or_pending"], 1)

    def test_failures_missing_latency_remain_in_denominator(self):
        r = self.good(outcome="timeout", timing=None)
        stats = s.aggregate([r], composite=True)
        self.assertEqual(stats["bad"], 1)
        self.assertEqual(stats["included_or_pending"], 1)
        self.assertEqual(stats["good_ratio_lower"], 0)

    def test_success_with_missing_latency_is_not_good_composite(self):
        self.assertEqual(s.slo_decision(self.good(timing=None)).state, s.State.UNKNOWN)
        missing_tpot = s.Timing(.5, None, .03, 2)
        self.assertEqual(s.slo_decision(self.good(timing=missing_tpot)).state, s.State.UNKNOWN)
        self.assertEqual(s.slo_decision(self.good(bucket="unclassified")).state, s.State.UNKNOWN)

    def test_known_breach_takes_precedence_over_other_missing_values(self):
        timing = s.Timing(3, None, None, 4)
        self.assertEqual(s.slo_decision(self.good(timing=timing)).state, s.State.BAD)
        boundary = s.Timing(2, .06, .5, 60)
        self.assertEqual(s.slo_decision(self.good(timing=boundary)).state, s.State.GOOD)

    def test_exclusion_changes_both_numerator_and_denominator(self):
        requests = s.outcome_fixture()
        report = s.aggregate(requests)
        self.assertEqual((report["good"], report["bad"], report["excluded"], report["unknown"]),
                         (9400, 295, 305, 0))
        self.assertEqual(report["included_or_pending"], 9695)
        self.assertAlmostEqual(report["good_ratio_lower"], 9400/9695)
        self.assertEqual(sum(report["excluded_by_reason"].values()), 305)

    def test_unknown_results_are_visible_and_do_not_inflate_sli(self):
        records = [self.good(), self.good(request_id="r2", outcome="new_provider_result"),
                   self.good(request_id="r3", outcome="upstream_error"),
                   self.good(request_id="r4", outcome="auth_failed", stage="admission",
                             evidence="caller_credential_invalid")]
        report = s.aggregate(records)
        self.assertEqual(report["unknown"], 1)
        self.assertAlmostEqual(report["good_ratio_lower"], 1/3)
        self.assertAlmostEqual(report["good_ratio_upper"], 2/3)
        self.assertAlmostEqual(report["decision_coverage"], 2/3)

    def test_no_eligible_traffic_is_not_100_percent(self):
        self.assertIsNone(s.aggregate([])["good_ratio_lower"])
        r = self.good(outcome="auth_failed", stage="admission", evidence="caller_credential_invalid")
        self.assertIsNone(s.aggregate([r])["good_ratio_lower"])
        self.assertIsNone(s.percentile([], 99))
        self.assertIsNone(s.burn_rate(0, 0, .99))

    def test_duplicate_final_records_are_rejected(self):
        r = self.good()
        with self.assertRaises(ValueError):
            s.aggregate([r, r])
        with self.assertRaises(ValueError):
            s.aggregate([replace(r, request_id="")])

    def test_paired_workload_changes_only_target_group(self):
        before, after = s.paired_workload(1000, 7)
        self.assertTrue(any(r.model == "large" and r.bucket == "long" for r in before))
        for a, b in zip(before, after):
            self.assertEqual((a.model, a.bucket), (b.model, b.bucket))
            factor = 2.2 if a.model == "large" and a.bucket == "long" else 1
            self.assertAlmostEqual(b.timing.ttft_s, a.timing.ttft_s*factor)
            self.assertEqual(a.timing.tpot_s, b.timing.tpot_s)
        self.assertEqual(s.paired_workload(100, 7), s.paired_workload(100, 7))

    def test_percentile_definition_and_burn_rate(self):
        self.assertEqual(s.percentile([1, 2, 3, 4], 50), 2)
        self.assertEqual(s.percentile([1, 2, 3, 4], 100), 4)
        self.assertAlmostEqual(s.burn_rate(300, 10000, .99), 3)
        with self.assertRaises(ValueError):
            s.burn_rate(5, 4, .99)
        with self.assertRaises(ValueError):
            s.Contract(target=1)


if __name__ == "__main__":
    unittest.main()
