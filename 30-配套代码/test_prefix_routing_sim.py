import math
import random
import unittest
from dataclasses import replace
from prefix_routing_sim import (Config, Request, PrefixCache, POLICIES, choose,
    generate_workload, workload_hash, simulate, summarize, quantile)

BASE = Config(replicas=1, customers=3, prefix_tokens=6, suffix_tokens=2,
              cache_tokens=6, prefill_tps=8, duration=10, event_delay=.5)

def run(arrivals, policy='events', cfg=BASE):
    return simulate(tuple(Request(i,t,c) for i,(t,c) in enumerate(arrivals)), policy, cfg, trace=True)

class SimulationTests(unittest.TestCase):
    def test_completion_creates_cache_and_queued_request_can_reuse(self):
        r=run([(0,0),(.1,0)])
        self.assertEqual([x['actual_hit'] for x in r['records']], [False,True])
        self.assertEqual([x['predicted_hit'] for x in r['records']], [False,False])
        self.assertEqual([x['finish'] for x in r['records']], [1,1.25])
        self.assertEqual([x['time'] for x in r['timeline'] if x['kind']=='index'], [1.5])
        self.assertEqual(r['computed_tokens'],10)
        self.assertEqual(r['hit_tokens'],6)

    def test_arrival_does_not_evict(self):
        r=run([(0,0),(1.1,0),(1.2,1)],cfg=replace(BASE,event_delay=0))
        changes=[x for x in r['timeline'] if x['kind']=='complete']
        self.assertEqual([(x['time'],x['cache']) for x in changes],[(1,[0]),(1.35,[0]),(2.35,[1])])

    def test_lru_refresh_and_eviction(self):
        cache=PrefixCache(12,6)
        self.assertEqual(cache.complete(0),[('add',0)])
        cache.complete(1)
        self.assertEqual(cache.complete(0),[])
        self.assertEqual(cache.complete(2),[('remove',1),('add',2)])
        self.assertEqual(list(cache.entries),[0,2])
        r=run([(0,0),(2,1),(4,0)])
        self.assertEqual(r['evictions'],2)
        self.assertEqual(r['hit_tokens'],0)

    def test_delayed_index_is_not_actual_cache(self):
        r=run([(0,0),(1.1,0)])
        self.assertFalse(r['records'][1]['predicted_hit'])
        self.assertTrue(r['records'][1]['actual_hit'])
        self.assertEqual(r['prediction_false_negative'],1)

    def test_delayed_eviction_can_give_stale_positive(self):
        r=run([(0,0),(2,1),(3.1,0)])
        self.assertTrue(r['records'][2]['predicted_hit'])
        self.assertFalse(r['records'][2]['actual_hit'])
        self.assertEqual(r['prediction_false_positive'],1)
        self.assertEqual(r['cache_event_batches_sent'],r['cache_event_batches_received'])

    def test_history_guesses_before_completion(self):
        r=run([(0,0),(.1,0)],'history')
        self.assertTrue(r['records'][1]['predicted_hit'])
        self.assertEqual(r['cache_event_batches_sent'],0)

    def test_history_ttl_expires_at_boundary(self):
        cfg=replace(BASE,history_ttl=1)
        _,prediction=choose('history',0,1,[0],{(0,0):0},[set()],cfg,random.Random(1))
        self.assertFalse(prediction)

    def test_same_timestamp_completion_then_index_then_arrival(self):
        r=run([(0,0),(1,0)],cfg=replace(BASE,event_delay=0))
        self.assertEqual([x['kind'] for x in r['timeline'] if x['time']==1],['complete','index','route','start'])
        self.assertTrue(r['records'][1]['predicted_hit'])
        self.assertTrue(r['records'][1]['actual_hit'])

    def test_no_cache_and_known_service(self):
        r=run([(0,0),(2,0)],cfg=replace(BASE,cache_tokens=5))
        self.assertEqual(r['ttft_mean'],1)
        self.assertEqual(r['computed_tokens'],16)
        self.assertEqual(r['cache_event_batches_sent'],0)
        self.assertEqual(r['token_hit_fraction'],0)

    def test_cutoff_and_drain_conservation(self):
        r=run([(0,0),(.1,1),(.2,2)],cfg=replace(BASE,duration=.5))
        self.assertEqual(r['cutoff'],dict(completed=0,running=1,waiting=2))
        self.assertEqual(r['completed'],3)
        self.assertEqual(r['final_completion'],3)
        self.assertEqual(r['ttft_p99'],2.8)
        self.assertEqual(r['computed_tokens']+r['hit_tokens'],r['prompt_tokens'])

    def test_completion_at_cutoff_is_completed(self):
        r=run([(0,0)],cfg=replace(BASE,duration=1))
        self.assertEqual(r['cutoff'],dict(completed=1,running=0,waiting=0))

    def test_empty_workload(self):
        r=run([])
        self.assertIsNone(r['ttft_p99'])
        self.assertIsNone(r['token_hit_fraction'])
        self.assertEqual(sum(r['cutoff'].values()),0)

    def test_common_workload_is_immutable_and_hash_matches(self):
        cfg=replace(BASE,replicas=2,rate=3)
        requests=generate_workload(cfg,1,7)
        digest=workload_hash(requests)
        rows=[simulate(requests,p,cfg,seed=7) for p in POLICIES]
        self.assertEqual({r['workload_sha256'] for r in rows},{digest})
        self.assertEqual(requests,generate_workload(cfg,1,7))
        self.assertNotEqual(requests,generate_workload(cfg,1,8))
        self.assertEqual(workload_hash(requests),digest)

    def test_score_trades_cache_against_inflight(self):
        cfg=replace(BASE,replicas=2,seconds_per_inflight=.3)
        args=(0,0,[3,0],{},[{0},set()],cfg,random.Random(1))
        self.assertEqual(choose('events',*args),(1,False))
        self.assertEqual(choose('events',0,0,[1,0],{},[{0},set()],cfg,random.Random(1)),(0,True))
        self.assertEqual(choose('least_inflight',0,0,[1,0],{},[{0},set()],cfg,random.Random(1)),(1,None))

    def test_invalid_configs_and_requests(self):
        for name,value in [('replicas',0),('cache_tokens',-1),('rate',float('nan')),('event_delay',-1),('duration',float('inf')),('history_ttl',0),('prefix_tokens',True)]:
            with self.subTest(name=name),self.assertRaises(ValueError):
                replace(BASE,**{name:value}).validate()
        for reqs in [(Request(1,0,0),),(Request(0,10,0),),(Request(0,0,3),),(Request(0,1,0),Request(1,0,0))]:
            with self.assertRaises(ValueError):simulate(reqs,'events',BASE)
        with self.assertRaises(ValueError):simulate((),'unknown',BASE)
        with self.assertRaises(ValueError):generate_workload(BASE,-1,1)

    def test_drain_limit_fails_instead_of_publishing_partial_metrics(self):
        with self.assertRaises(RuntimeError):run([(0,0)],cfg=replace(BASE,duration=.1,max_drain=.1))

    def test_nearest_rank_and_run_summary(self):
        self.assertEqual(quantile([4,1,3,2],.5),2)
        self.assertEqual(quantile([4,1,3,2],.99),4)
        self.assertIsNone(quantile([],.99))
        with self.assertRaises(ValueError):quantile([1],0)
        rows=[]
        for p in POLICIES:
            for seed,arrivals in enumerate([[(0,0)],[(0,0),(.1,1)]]):
                r=run(arrivals,p);r.update(zipf=0,seed=seed);rows.append(r)
        summary=summarize(rows)
        self.assertEqual(len(summary),5)
        for row in summary:
            self.assertEqual(row['runs'],2)
            self.assertEqual(row['ttft_p99'],dict(median=1.45,min=1,max=1.9))

if __name__=='__main__':unittest.main()
