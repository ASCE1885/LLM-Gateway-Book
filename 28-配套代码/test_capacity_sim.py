"""Small hand-calculated cases for accounting, scheduling and censoring."""
from dataclasses import replace
import unittest
from capacity_sim import Config, Request, fingerprint, percentile, simulate, summary, workload


class CapacityTests(unittest.TestCase):
    cfg = Config(slots=1, mean_service=2, prefill=.2, spill_threshold=100, defer_threshold=100)

    def run_case(self, reqs, policy='A', cfg=None, horizon=1):
        return simulate(reqs, horizon, policy, cfg or self.cfg, include_records=True)

    def test_tail_is_drained_and_counts_balance(self):
        r=self.run_case([Request(0,0,True,2),Request(1,.1,True,3)])
        self.assertEqual(r['cutoff'],dict(local_waiting=1,local_running=1,cloud_inflight=0,completed=0,deferred=0))
        self.assertEqual(r['completed_after_drain'],2)
        self.assertAlmostEqual(r['groups']['interactive']['ttft_p99'],2.1)
        self.assertEqual(r['drain_seconds'],4)

    def test_priority_is_nonpreemptive(self):
        reqs=[Request(0,0,False,4),Request(1,.1,False,2),Request(2,.2,True,1)]
        r=self.run_case(reqs,'C')['records']
        self.assertEqual([x['start'] for x in r],[0,5,4])
        self.assertEqual(self.run_case(reqs,'A')['records'][2]['start'],6)

    def test_threshold_is_not_actual_wait_bound(self):
        cfg=replace(self.cfg,mean_service=1,spill_threshold=1)
        r=self.run_case([Request(0,0,True,10),Request(1,.1,True,1)],'B',cfg)
        self.assertEqual(r['routes']['cloud'],0) # equality does not spill
        self.assertGreater(r['groups']['interactive']['ttft_p99'],1)

    def test_cloud_is_inflight_at_cutoff_then_completes(self):
        cfg=replace(self.cfg,spill_threshold=0)
        r=self.run_case([Request(0,0,True,2),Request(1,.1,True,2)],'B',cfg)
        self.assertEqual(r['cutoff']['cloud_inflight'],1)
        self.assertAlmostEqual(r['records'][1]['first']-.1,.8)
        self.assertAlmostEqual(r['records'][1]['end']-.1,2.6)

    def test_deferred_is_unresolved_not_a_zero_latency_success(self):
        cfg=replace(self.cfg,defer_threshold=0)
        r=self.run_case([Request(0,0,False,2),Request(1,.1,False,2)],'C',cfg)
        self.assertEqual(r['unresolved_deferred'],1)
        self.assertEqual(r['groups']['batch']['completed'],1)
        self.assertEqual(r['groups']['batch']['deadline_met_fraction'],.5)
        self.assertIsNone(r['records'][1]['end'])

    def test_deadline_from_arrival_not_service_start(self):
        cfg=replace(self.cfg,batch_deadline=3)
        r=self.run_case([Request(0,0,False,2),Request(1,.1,False,2)],cfg=cfg)
        self.assertEqual(r['groups']['batch']['deadline_met'],1)
        self.assertAlmostEqual(r['groups']['batch']['completion_p99'],3.9)

    def test_completion_at_arrival_releases_slot_first(self):
        r=self.run_case([Request(0,0,True,2),Request(1,2,True,2)],horizon=3)
        self.assertEqual(r['records'][1]['start'],2)
        self.assertEqual(r['cutoff']['completed'],1)

    def test_multiple_slots_tied_completions_and_arrivals(self):
        cfg=replace(self.cfg,slots=2)
        reqs=[Request(i,0,True,2) for i in range(5)]
        r=self.run_case(reqs,cfg=cfg)
        self.assertEqual([x['start'] for x in r['records']],[0,0,2,2,4])
        self.assertEqual(r['cutoff']['local_waiting'],3)

    def test_empty_cohort_and_quantiles(self):
        r=self.run_case([])
        self.assertIsNone(r['groups']['interactive']['ttft_p99'])
        self.assertIsNone(r['groups']['batch']['deadline_met_fraction'])
        self.assertIsNone(percentile([], .99))
        self.assertEqual(percentile(list(range(1,101)), .99),99)
        self.assertEqual(percentile([1,9], .99),9)

    def test_drain_limit_refuses_partial_statistics(self):
        cfg=replace(self.cfg,max_drain=.5)
        with self.assertRaises(RuntimeError):
            self.run_case([Request(0,0,True,10)],cfg=cfg)
        with self.assertRaises(RuntimeError):
            self.run_case([Request(0,0,True,.3),Request(1,.1,True,10)],'B',replace(cfg,spill_threshold=0))

    def test_same_workload_across_policies_and_no_mutation(self):
        reqs=workload(1.3,30,4,self.cfg)
        before=fingerprint(reqs)
        for p in 'ABC':
            r=simulate(reqs,30,p,self.cfg)
            self.assertEqual(before,r['workload_sha256'])
            self.assertEqual(sum(r['routes'].values()),len(reqs))
            self.assertEqual(sum(r['cutoff'].values()),len(reqs))
            self.assertEqual(r['completed_after_drain']+r['unresolved_deferred'],len(reqs))
        self.assertEqual(before,fingerprint(reqs))
        self.assertEqual(reqs,workload(1.3,30,4,self.cfg))

    def test_invalid_inputs(self):
        for cfg in [replace(self.cfg,slots=0),replace(self.cfg,mean_service=.1),replace(self.cfg,cloud_ttft=float('nan'))]:
            with self.assertRaises(ValueError): self.run_case([],cfg=cfg)
        for reqs in [[Request(1,0,True,2)],[Request(0,1,True,2)],[Request(0,0,True,.1)]]:
            with self.assertRaises(ValueError): self.run_case(reqs)
        with self.assertRaises(ValueError): self.run_case([],'Z')
        with self.assertRaises(ValueError): workload(0,2,1)

    def test_summary_is_median_of_seed_quantiles(self):
        runs=[]
        for i, duration in enumerate((1,4,10)):
            for policy in 'ABC':
                r=self.run_case([Request(0,0,False,duration)])
                runs.append(dict(r,load=.7,seed=i,policy=policy))
        rows=summary(runs)
        self.assertEqual(rows[0]['batch_completion_p99'],dict(median=4,min=1,max=10))
        self.assertIsNone(rows[0]['interactive_p99']['median'])


if __name__=='__main__': unittest.main()
