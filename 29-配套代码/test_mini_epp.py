"""离线边界测试：不连接网关或模型，不验证 ext_proc 协议。"""
from dataclasses import replace
import itertools
import unittest

from mini_epp import Endpoint, Policy, Request, pick


MODEL = "qwen3-32b"
SQL = frozenset({"sql-lora"})


def endpoint(addr="10.0.0.11:8000", **changes):
    return replace(Endpoint(addr, MODEL, 0, 0.1), **changes)


class PickerTests(unittest.TestCase):
    def test_unknown_model_is_not_routed_to_base_model(self):
        for model in ("private-lora", "other-base", ""):
            with self.subTest(model=model):
                d = pick(Request(model), [endpoint()])
                self.assertEqual(d.status, 400)
                self.assertFalse(d.endpoints)

    def test_request_specific_allowlist_is_enforced(self):
        e = endpoint(servable_loras=SQL, loaded_loras=SQL)
        d = pick(Request("sql-lora"), [e], Policy(allowed_loras=frozenset()))
        self.assertEqual(d.status, 400)

    def test_known_adapter_with_no_capable_endpoint(self):
        d = pick(Request("sql-lora"), [endpoint()])
        self.assertEqual(d.status, 503)
        self.assertIsNone(d.endpoint_header)

    def test_loadable_nonresident_adapter_is_eligible(self):
        e = endpoint(servable_loras=SQL)
        d = pick(Request("sql-lora"), [e])
        self.assertEqual(d.endpoints, (e.addr,))

    def test_residency_does_not_grant_eligibility(self):
        e = endpoint(loaded_loras=SQL)  # 目录中不再获准服务，即使仍有驻留状态
        self.assertEqual(pick(Request("sql-lora"), [e]).status, 503)

    def test_saturated_resident_does_not_route_to_incapable_idle(self):
        busy = endpoint(servable_loras=SQL, loaded_loras=SQL, waiting=1000, kv_util=0.999)
        idle = endpoint("10.0.0.12:8000")
        d = pick(Request("sql-lora"), [busy, idle])
        self.assertEqual(d.status, 503)
        self.assertFalse(d.endpoints)

    def test_all_backups_obey_eligibility_even_with_high_cache_score(self):
        good = endpoint(servable_loras=SQL)
        wrong_adapter = endpoint("10.0.0.12:8000")
        wrong_model = endpoint("10.0.0.13:8000", base_model="other", servable_loras=SQL)
        req = Request("sql-lora", {wrong_adapter.addr: 1, wrong_model.addr: 1})
        d = pick(req, [good, wrong_adapter, wrong_model])
        self.assertEqual(d.endpoints, (good.addr,))

    def test_subset_absent_empty_and_nonempty(self):
        a, b = endpoint(), endpoint("10.0.0.12:8000")
        self.assertEqual(len(pick(Request(MODEL), [a, b]).endpoints), 2)
        self.assertEqual(pick(Request(MODEL), [a, b], subset=frozenset()).status, 503)
        self.assertEqual(pick(Request(MODEL), [a, b], subset=frozenset({b.addr})).endpoints, (b.addr,))
        self.assertEqual(pick(Request(MODEL), [a], subset=frozenset({b.addr})).status, 503)

    def test_subset_with_no_ready_endpoint_never_expands(self):
        a, b = endpoint(ready=False), endpoint("10.0.0.12:8000")
        d = pick(Request(MODEL), [a, b], subset=frozenset({a.addr}))
        self.assertEqual(d.status, 503)

    def test_capacity_boundary_and_service_classes(self):
        for changes in ({"waiting": 20}, {"kv_util": 0.95}, {"waiting": 1000, "kv_util": 0.999}):
            for sheddable, status in ((True, 429), (False, 503)):
                with self.subTest(changes=changes, sheddable=sheddable):
                    d = pick(Request(MODEL), [endpoint(**changes)], Policy(sheddable=sheddable))
                    self.assertEqual(d.status, status)
                    self.assertFalse(d.endpoints)
        self.assertEqual(pick(Request(MODEL), [endpoint(waiting=19, kv_util=0.949)]).status, 200)

    def test_missing_stale_and_invalid_metrics_are_not_idle(self):
        cases = [{"waiting": x} for x in (None, -1, 0.5, True)]
        cases += [{"kv_util": x} for x in (None, -0.1, 1.1, float("nan"), float("inf"), True)]
        cases += [{"metrics_age_s": x} for x in (None, -1, 5.001, float("nan"), float("inf"))]
        for changes in cases:
            with self.subTest(changes=changes):
                d = pick(Request(MODEL), [endpoint(**changes)], Policy(sheddable=True))
                self.assertEqual((d.status, d.reason), (503, "metrics_unavailable"))
        self.assertEqual(pick(Request(MODEL), [endpoint(metrics_age_s=5)]).status, 200)

    def test_bad_metrics_do_not_hide_a_good_candidate(self):
        bad, good = endpoint(waiting=None), endpoint("10.0.0.12:8000")
        d = pick(Request(MODEL, {bad.addr: 1}), [bad, good])
        self.assertEqual(d.endpoints, (good.addr,))

    def test_empty_pool_and_all_not_ready(self):
        for pool in ([], [endpoint(ready=False)]):
            self.assertEqual(pick(Request(MODEL), pool).status, 503)

    def test_invalid_optional_prefix_estimate_is_ignored(self):
        e = endpoint()
        baseline = pick(Request(MODEL), [e]).scores
        for value in (None, -1, 1.01, float("nan"), float("inf"), True):
            with self.subTest(value=value):
                self.assertEqual(pick(Request(MODEL, {e.addr: value}), [e]).scores, baseline)

    def test_prefix_and_residency_can_change_only_eligible_order(self):
        a = endpoint(waiting=2, kv_util=0.55, servable_loras=SQL, loaded_loras=SQL)
        b = endpoint("10.0.0.12:8000", waiting=9, kv_util=0.88, servable_loras=SQL)
        self.assertEqual(pick(Request(MODEL), [a, b]).endpoints[0], a.addr)
        self.assertEqual(pick(Request(MODEL, {b.addr: .9}), [a, b]).endpoints[0], b.addr)
        self.assertEqual(pick(Request("sql-lora"), [a, b]).endpoints[0], a.addr)

    def test_fallback_limit_and_duplicate_endpoint_config(self):
        a, b = endpoint(), endpoint("10.0.0.12:8000")
        self.assertEqual(len(pick(Request(MODEL), [a, b], Policy(fallbacks=0)).endpoints), 1)
        with self.assertRaises(ValueError):
            pick(Request(MODEL), [a, a])

    def test_invalid_policy_fails_instead_of_relaxing_limits(self):
        for changes in ({"queue_limit": 0}, {"queue_limit": True}, {"kv_limit": 1.1},
                        {"kv_limit": float("nan")}, {"max_metrics_age_s": -1},
                        {"fallbacks": -1}, {"sheddable": "high"},
                        {"allowed_loras": frozenset({MODEL})}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                pick(Request(MODEL), [endpoint()], replace(Policy(), **changes))

    def test_hard_constraints_hold_across_combined_states(self):
        good = endpoint(servable_loras=SQL)
        for ready, model_ok, adapter_ok, fresh, capacity in itertools.product((False, True), repeat=5):
            candidate = endpoint("10.0.0.12:8000", ready=ready,
                                 base_model=MODEL if model_ok else "other",
                                 servable_loras=SQL if adapter_ok else frozenset(),
                                 metrics_age_s=0 if fresh else 100,
                                 waiting=0 if capacity else 1000)
            d = pick(Request("sql-lora", {candidate.addr: 1}), [good, candidate])
            self.assertEqual(candidate.addr in d.endpoints,
                             all((ready, model_ok, adapter_ok, fresh, capacity)))


if __name__ == "__main__":
    unittest.main()
