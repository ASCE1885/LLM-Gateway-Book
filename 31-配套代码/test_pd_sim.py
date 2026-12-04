import math
import unittest
from dataclasses import replace
from pd_sim import Config, Request, MODES, CASES, simulate, workload, workload_hash, quantile, summarize

BASE=Config(duration=20,short_tokens=2,long_tokens=4,output_tokens=3,base_seconds=.1,
            seconds_per_decode=0,seconds_per_prefill_token=.1,mixed_chunk=2,pure_chunk=4,
            pd_threshold=2,transfer_seconds_per_token=.05)

def run(items, mode='pd', cfg=BASE):
    requests=tuple(Request(i,t,n) for i,(t,n) in enumerate(items))
    return simulate(requests,mode,cfg,trace=True)

class SimulationTests(unittest.TestCase):
    def test_local_first_token_is_after_prefill(self):
        r=run([(0,2)],'colocated');row=r['records'][0]
        self.assertAlmostEqual(row['prefill_done'],.3)
        self.assertAlmostEqual(row['token_times'][0],.4)
        self.assertAlmostEqual(r['ttft_p50'],.4)
        self.assertEqual(r['output_tokens'],3)
        self.assertEqual(r['itl_count'],2)
        self.assertAlmostEqual(r['itl_p50'],.1)

    def test_remote_first_token_is_after_transfer_and_decode(self):
        r=run([(0,2)]);s=r['records'][0]
        self.assertAlmostEqual(s['prefill_done'],.3)
        self.assertAlmostEqual(s['transfer_end'],.4)
        self.assertAlmostEqual(s['token_times'][0],.5)
        self.assertAlmostEqual(r['ttft_p99'],.5)

    def test_transfer_delay_is_not_an_itl(self):
        r=run([(0,2)],cfg=replace(BASE,transfer_seconds_per_token=2))
        self.assertAlmostEqual(r['ttft_p50'],4.4)
        self.assertAlmostEqual(r['itl_p99'],.1)
        self.assertEqual(r['itl_count'],2)

    def test_one_output_has_no_inter_token_intervals(self):
        r=run([(0,2)],cfg=replace(BASE,output_tokens=1))
        self.assertEqual(r['output_tokens'],1)
        self.assertEqual(r['itl_count'],0)
        self.assertIsNone(r['itl_p99'])
        self.assertEqual(r['final_completion'],r['records'][0]['token_times'][0])

    def test_zero_transfer_still_requires_decode(self):
        r=run([(0,2)],cfg=replace(BASE,transfer_seconds_per_token=0))
        self.assertAlmostEqual(r['ttft_p50'],.4)
        self.assertEqual(r['transfer_count'],1)
        self.assertEqual(r['transfer_busy_seconds'],0)

    def test_shared_link_serializes_transfers(self):
        r=run([(0,2),(0,2)],cfg=replace(BASE,transfer_seconds_per_token=1))
        a,b=r['records']
        self.assertAlmostEqual(a['transfer_end'],2.3)
        self.assertAlmostEqual(b['prefill_done'],.6)
        self.assertAlmostEqual(b['transfer_start'],a['transfer_end'])
        self.assertAlmostEqual(r['transfer_wait_seconds'],1.7)

    def test_arrivals_do_not_join_started_iteration(self):
        r=run([(0,2),(.1,2)],'selective')
        a,b=r['records']
        self.assertAlmostEqual(a['prefill_done'],.3)
        self.assertAlmostEqual(b['prefill_done'],.6)
        self.assertAlmostEqual(a['token_times'][0],.6)
        self.assertAlmostEqual(b['token_times'][0],.7)
        self.assertEqual(r['timeline'][0]['decode_requests'],[])

    def test_mixed_iteration_delays_existing_decode(self):
        r=run([(0,2),(.45,2)],'selective',replace(BASE,output_tokens=6))
        times=r['records'][0]['token_times']
        gaps=[b-a for a,b in zip(times,times[1:])]
        self.assertAlmostEqual(max(gaps),.3)
        self.assertGreater(r['per_worker'][1]['mixed_iterations'],0)

    def test_pure_decode_has_no_prefill_interference(self):
        r=run([(0,2),(.45,4)],cfg=replace(BASE,output_tokens=10))
        self.assertEqual(r['per_worker'][1]['mixed_iterations'],0)
        self.assertTrue(all(x['prefill_tokens']==0 for x in r['timeline'] if x['worker']==1))

    def test_selective_threshold_is_strict(self):
        r=run([(0,2),(1,3)],'selective')
        self.assertEqual([s['remote'] for s in r['records']],[False,True])
        self.assertEqual(r['transfer_count'],1)
        self.assertEqual(r['short']['requests'],1)
        self.assertEqual(r['long']['requests'],1)

    def test_prefill_chunks_and_long_request_drain(self):
        r=run([(0,9)])
        self.assertEqual([e['prefill_tokens'] for e in r['timeline'] if e['worker']==0],[4,4,1])
        self.assertTrue(math.isfinite(r['final_completion']))
        self.assertEqual(r['prefill_tokens'],9)

    def test_cutoff_keeps_transfer_and_drains(self):
        r=run([(0,2)],cfg=replace(BASE,duration=.35))
        self.assertEqual(r['cutoff'],dict(prefill=0,transfer=1,decode=0,completed=0))
        self.assertEqual(r['completed'],1)
        self.assertGreater(r['final_completion'],.35)

    def test_cutoff_keeps_queued_prefill(self):
        r=run([(0,2),(.1,2)],cfg=replace(BASE,duration=.2))
        self.assertEqual(r['cutoff']['prefill'],2)
        self.assertEqual(sum(r['cutoff'].values()),2)

    def test_completion_at_cutoff_is_completed(self):
        cfg=replace(BASE,base_seconds=.25,seconds_per_prefill_token=.25,
                    transfer_seconds_per_token=0,output_tokens=1,duration=1)
        r=run([(0,2)],cfg=cfg)
        self.assertEqual(r['cutoff']['completed'],1)
        self.assertEqual(r['final_completion'],1)

    def test_same_timestamp_arrivals_share_next_iteration(self):
        r=run([(0,2),(.25,2)],'selective',replace(BASE,base_seconds=.125,seconds_per_prefill_token=.0625))
        self.assertEqual(r['completed'],2)
        self.assertEqual(r['timeline'][1]['start'],.25)
        self.assertEqual(r['timeline'][1]['prefill_request'],1)
        self.assertEqual(r['timeline'][1]['decode_requests'],[0])
        for s in r['records']:
            self.assertTrue(all(b>a for a,b in zip(s['token_times'],s['token_times'][1:])))

    def test_empty_workload(self):
        r=run([])
        self.assertEqual(r['arrivals'],0)
        self.assertIsNone(r['ttft_p99'])
        self.assertEqual(sum(r['cutoff'].values()),0)

    def test_workload_window_and_same_input(self):
        cfg=replace(BASE,rate=5,duration=2)
        reqs=workload(cfg,7);digest=workload_hash(reqs)
        self.assertTrue(all(0<=r.arrival<2 for r in reqs))
        for mode in MODES:
            r=simulate(reqs,mode,cfg)
            self.assertEqual(r['workload_sha256'],digest)
            self.assertEqual(r['output_tokens'],len(reqs)*3)
            self.assertEqual(r['itl_count'],len(reqs)*2)
            self.assertEqual(r['prefill_tokens'],sum(q.input_tokens for q in reqs))
        self.assertEqual(reqs,workload(cfg,7))
        self.assertEqual(reqs,workload(replace(cfg,transfer_seconds_per_token=10),7))
        self.assertNotEqual(reqs,workload(cfg,8))

    def test_drain_limit_fails(self):
        with self.assertRaises(RuntimeError):run([(0,2)],cfg=replace(BASE,duration=.1,max_drain=.1))

    def test_invalid_config_mode_and_requests(self):
        for name,value in [('rate',0),('duration',float('nan')),('output_tokens',0),('mixed_chunk',True),('transfer_seconds_per_token',-1),('long_fraction',1.1)]:
            with self.subTest(name=name),self.assertRaises(ValueError):replace(BASE,**{name:value}).validate()
        with self.assertRaises(ValueError):run([(0,2)],'typo')
        for reqs in [(Request(1,0,2),),(Request(0,20,2),),(Request(0,0,0),),(Request(0,1,2),Request(1,0,2))]:
            with self.assertRaises(ValueError):simulate(reqs,'pd',BASE)

    def test_quantile_and_per_run_summary(self):
        self.assertEqual(quantile([1,2,3,4],.5),2)
        self.assertEqual(quantile([1,2,3,4],.99),4)
        with self.assertRaises(ValueError):quantile([1],0)
        rows=[]
        for case in CASES:
            for mode in MODES:
                for token_count in (1,2):
                    row=run([(0,token_count)],mode);row['case']=case;rows.append(row)
        for row in summarize(rows):
            values=[r['ttft_p99'] for r in rows if r['case']==row['case'] and r['mode']==row['mode']]
            self.assertAlmostEqual(row['ttft_p99']['median'],sum(values)/2)
            self.assertEqual(row['ttft_p99']['min'],min(values))
            self.assertEqual(row['ttft_p99']['max'],max(values))

if __name__=='__main__':unittest.main()
