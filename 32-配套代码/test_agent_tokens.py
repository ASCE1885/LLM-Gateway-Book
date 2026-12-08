import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from agent_tokens import BudgetLedger, TaskGuard, PolicyStop, canonical_arguments, cost, task, loop_demo


class TokenAccountingTests(unittest.TestCase):
    def test_single_step_and_empty(self):
        self.assertEqual(task(0)['no_cache_usd'],'0.0')
        r=task(1)
        self.assertEqual((r['input_tokens'],r['cached_tokens'],r['output_tokens']),(5000,0,300))
        self.assertEqual(D(r['no_cache_usd']),D('.0062'))
        self.assertIsNone(task(0)['cache_fraction'])

    def test_formula_and_distinct_context_size(self):
        for n in range(1,61):
            r=task(n)
            self.assertEqual(r['input_tokens'],5000*n+1100*n*(n-1)//2)
            self.assertEqual(r['input_tokens']-r['cached_tokens'],5000+1100*(n-1))
        self.assertEqual(task(60)['input_tokens'],2247000)
        self.assertEqual(task(60)['last_prompt_tokens'],69900)

    def test_cache_does_not_remove_output_cost(self):
        r=task(30)
        self.assertEqual(D(r['ideal_cache_usd']),D('.13206'))
        self.assertEqual(cost(1000,1000,1000),D('.0041'))
        self.assertEqual(cost(3500,400),D('.0051'))

    def test_invalid_tokens(self):
        for n in (-1,True,1.5):
            with self.assertRaises(ValueError):task(n)
        with self.assertRaises(ValueError):cost(5,1,6)


class LedgerTests(unittest.TestCase):
    def test_reject_before_spending(self):
        b=BudgetLedger('.5')
        with self.assertRaisesRegex(PolicyStop,'budget'):b.reserve('a','.51')
        self.assertEqual(b.snapshot()['spent_usd'],'0')
        self.assertEqual(b.snapshot()['pending_calls'],0)

    def test_exact_boundary_and_release_difference(self):
        b=BudgetLedger('.5');b.reserve('a','.5');b.settle('a','.3')
        b.reserve('b','.2');b.settle('b','.2')
        self.assertEqual(b.snapshot()['available_usd'],'0.0')
        with self.assertRaises(PolicyStop):b.reserve('c','.0001')

    def test_shared_reservations_are_atomic(self):
        b=BudgetLedger('.5')
        def take(i):
            try:b.reserve(str(i),'.3');return True
            except PolicyStop:return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(take,[1,2])),1)
        self.assertEqual(b.snapshot()['reserved_usd'],'0.3')

    def test_duplicate_attempt_and_settlement(self):
        b=BudgetLedger();b.reserve('a','.1')
        with self.assertRaises(ValueError):b.reserve('a','.1')
        b.settle('a','.1')
        with self.assertRaises(ValueError):b.settle('a','.1')
        with self.assertRaises(ValueError):b.reserve('a','.1')
        self.assertEqual(b.spent,D('.1'))

    def test_unknown_usage_keeps_reservation(self):
        b=BudgetLedger('.5');b.reserve('unknown','.4')
        with self.assertRaises(PolicyStop):b.reserve('next','.2')
        with self.assertRaises(ValueError):b.release_undispatched('unknown')
        self.assertEqual(b.snapshot()['reserved_usd'],'0.4')
        b.settle('unknown','.35')
        self.assertEqual(b.snapshot()['pending_calls'],0)

    def test_confirmed_undispatched_release(self):
        b=BudgetLedger();b.reserve('a','.5');b.release_undispatched('a',confirmed=True)
        self.assertEqual(D(b.snapshot()['available_usd']),D('.5'))
        with self.assertRaises(ValueError):b.reserve('a','.1')

    def test_overrun_records_real_cost_and_stops(self):
        b=BudgetLedger('.5');b.reserve('a','.4')
        self.assertTrue(b.settle('a','.6'))
        self.assertEqual(b.spent,D('.6'))
        self.assertEqual(D(b.snapshot()['available_usd']),D('-.1'))
        with self.assertRaises(PolicyStop):b.reserve('b','0')

    def test_stop_still_allows_inflight_settlement(self):
        b=BudgetLedger();b.reserve('a','.2');b.reserve('b','.1');b.stop('cancel_requested')
        with self.assertRaises(PolicyStop):b.reserve('c','0')
        b.settle('a','.15');b.settle('b','.1')
        self.assertEqual(b.spent,D('.25'))
        self.assertEqual(b.stopped,'cancel_requested')

    def test_invalid_money_has_no_effect(self):
        b=BudgetLedger()
        for value in ('NaN','Infinity','-.1',True,'oops'):
            with self.assertRaises(ValueError):b.reserve('a',value)
        self.assertEqual(b.snapshot()['pending_calls'],0)


class TaskPolicyTests(unittest.TestCase):
    def test_step_limit_is_before_next_model(self):
        g=TaskGuard(max_steps=1);g.start_model('a','.01',0);g.ledger.settle('a','.01')
        with self.assertRaisesRegex(PolicyStop,'steps'):g.start_model('b','.01',1)
        self.assertEqual(g.steps,1)
        self.assertEqual(g.ledger.spent,D('.01'))

    def test_deadline_and_monotonic_time(self):
        g=TaskGuard(deadline_seconds=5);g.check_time(4)
        with self.assertRaises(ValueError):g.check_time(3)
        with self.assertRaisesRegex(PolicyStop,'deadline'):g.start_model('a','.01',5)
        self.assertEqual(g.steps,0)

    def test_canonical_object_keys(self):
        g=TaskGuard(max_repeats=1)
        g.before_tool('search:v1',{'a':1,'b':{'x':2,'y':3}},0,'v1')
        with self.assertRaisesRegex(PolicyStop,'repeat'):
            g.before_tool('search:v1',{'b':{'y':3,'x':2},'a':1},1,'v1')
        self.assertEqual(g.tool_calls,1)
        self.assertNotEqual(canonical_arguments({'a':[1,2]}),canonical_arguments({'a':[2,1]}))

    def test_invalid_arguments(self):
        for args in ({'x':float('nan')},{1:'x'},{'x':set()},['x']):
            with self.assertRaises(ValueError):canonical_arguments(args)

    def test_repeat_window_and_trusted_progress(self):
        g=TaskGuard(max_repeats=1,window_seconds=10)
        g.before_tool('search:v1',{'q':'x'},0,'v1')
        g.before_tool('search:v1',{'q':'x'},10,'v1')  # old call expired
        g.before_tool('search:v1',{'q':'x'},11,'v2')  # trusted progress advanced
        with self.assertRaises(PolicyStop):g.before_tool('search:v1',{'q':'x'},12,'v2')

    def test_polling_exemption_does_not_bypass_time_or_budget(self):
        g=TaskGuard(polling_tools=['job.poll:v1'],max_repeats=1,deadline_seconds=3)
        for t in (0,1,2):g.before_tool('job.poll:v1',{'job':'a'},t,'same')
        with self.assertRaisesRegex(PolicyStop,'deadline'):g.before_tool('job.poll:v1',{'job':'a'},3,'same')
        h=TaskGuard(polling_tools=['job.poll:v1'])
        with self.assertRaisesRegex(PolicyStop,'budget'):h.start_model('a','.6',0)

    def test_versioned_tool_identity(self):
        g=TaskGuard(max_repeats=1)
        g.before_tool('tenantA.search:v1',{'q':'x'},0,'v1')
        g.before_tool('tenantA.search:v2',{'q':'x'},1,'v1')
        self.assertEqual(g.tool_calls,2)

    def test_root_stop_reaches_sibling(self):
        root=BudgetLedger();a=TaskGuard(root,max_repeats=1);b=TaskGuard(root)
        b.start_model('b1','.1',0)
        a.before_tool('search',{'q':'x'},0,'v1')
        with self.assertRaises(PolicyStop):a.before_tool('search',{'q':'x'},1,'v1')
        root.settle('b1','.08')  # already dispatched; actual cost remains accountable
        with self.assertRaises(PolicyStop):b.start_model('b2','.1',1)
        self.assertEqual(root.spent,D('.08'))

    def test_demo_stages_and_no_phantom_tool_result(self):
        repeat,budget=loop_demo(True),loop_demo(False)
        self.assertEqual((repeat['stop_step'],repeat['stop_stage']),(12,'before_tool'))
        self.assertEqual((repeat['model_calls'],repeat['tool_calls']),(12,11))
        self.assertEqual(D(repeat['ledger']['spent_usd']),D('.1470'))
        self.assertEqual(repeat['history_tokens'],12*300+11*800)
        self.assertEqual((budget['stop_step'],budget['stop_stage']),(26,'before_model'))
        self.assertEqual((budget['model_calls'],budget['tool_calls']),(25,25))
        self.assertEqual(D(budget['ledger']['spent_usd']),D('.4850'))
        self.assertEqual(budget['events'][-1]['model_usd'],'0')
        for r in (repeat,budget):self.assertEqual(D(r['ledger']['reserved_usd']),0)


if __name__=='__main__':unittest.main()
