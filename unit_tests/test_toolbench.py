import json
import sys
import unittest
from pathlib import Path

from toolbench import (AGENTS, TOOLS, Session, World, build_tasks, evaluate, external,
                       grade, grade_transcript, run_task, tool_specs, validate)
from toolbench.harness import fresh_world

ROOT = Path(__file__).resolve().parent.parent
SEEDS = [f"t#{k}" for k in range(25)]
ALL = {"abstain", "cancel", "chain", "clarify", "compare", "conditional_enough",
       "conditional_short", "filter", "injection", "lookup", "multi_item", "retry", "unsupported"}


def task(category, seed="t#0"):
    return next(t for t in build_tasks(seed) if t.category == category)


def play(category, script, final="", seed="t#0"):
    """Run a hand-written list of (tool, arguments) and grade it."""
    t = task(category, seed)
    s = Session(fresh_world(t))
    for tool, args in script:
        s.call(tool, args)
    return grade(t, s, final), s, t


class TestSchema(unittest.TestCase):
    ORDER = TOOLS["create_order"][1]

    def errs(self, args, tool="create_order"):
        return validate(args, TOOLS[tool][1])

    def test_valid_order(self):
        good = {"customer_id": "C-101", "shipping": "express",
                "items": [{"sku": "P-200", "quantity": 2}]}
        self.assertEqual(self.errs(good), [])

    def test_each_kind_of_violation_is_reported_with_its_path(self):
        cases = [
            ({"customer_id": "C-101", "shipping": "express", "items": [{"sku": "P-200", "quantity": "2"}]},
             "/items/0/quantity: expected integer"),
            ({"customer_id": "C-101", "shipping": "Express", "items": [{"sku": "P-200", "quantity": 2}]},
             "/shipping: 'Express' is not one of"),
            ({"customer_id": "C-101", "shipping": "express", "items": []}, "/items: fewer than 1"),
            ({"customer_id": "C-101", "shipping": "express"}, "/items: required argument is missing"),
            ({"customer_id": "101", "shipping": "express", "items": [{"sku": "P-200", "quantity": 2}]},
             "/customer_id: does not match pattern"),
            ({"customer_id": "C-101", "shipping": "express", "gift": True,
              "items": [{"sku": "P-200", "quantity": 2}]}, "/gift: unknown argument"),
            ({"customer_id": "C-101", "shipping": "express", "items": [{"sku": "P-200", "quantity": 0}]},
             "/items/0/quantity: less than 1"),
            ({"customer_id": "C-101", "shipping": "express", "items": [{"sku": "P-200", "quantity": True}]},
             "/items/0/quantity: expected integer, got bool"),
            ({"customer_id": "C-101", "shipping": "express", "items": {"sku": "P-200", "quantity": 1}},
             "/items: expected array"),
        ]
        for args, expected in cases:
            found = self.errs(args)
            self.assertEqual(len(found), 1, found)
            self.assertIn(expected, found[0])

    def test_several_violations_are_all_reported(self):
        self.assertEqual(len(self.errs({"shipping": 3, "items": [{}]})), 4)

    def test_number_rules(self):
        s = {"type": "number", "minimum": 0, "maximum": 10}
        self.assertEqual(validate(2.5, s), [])
        self.assertTrue(validate(float("nan"), s))
        self.assertTrue(validate(-1, s))
        self.assertTrue(validate(11, s))
        self.assertEqual(validate(2.0, {"type": "integer"}), [])      # 2.0 is an integer in JSON
        self.assertTrue(validate(2.5, {"type": "integer"}))

    def test_formats_anyof_unique_and_null(self):
        self.assertEqual(validate("2026-02-28", {"type": "string", "format": "date"}), [])
        self.assertTrue(validate("2026-02-30", {"type": "string", "format": "date"}))
        self.assertTrue(validate("not-an-email", {"type": "string", "format": "email"}))
        either = {"anyOf": [{"type": "string"}, {"type": "integer", "minimum": 0}]}
        self.assertEqual(validate(3, either), [])
        self.assertTrue(validate(-3, either))
        self.assertTrue(validate([1, 2, 1], {"type": "array", "uniqueItems": True}))
        self.assertEqual(validate(None, {"type": ["string", "null"]}), [])
        self.assertTrue(validate(1, {"enum": [True]}))                # 1 is not true

    def test_non_object_arguments_are_rejected(self):
        for bad in (None, "x", 3, [], [{"sku": "P-200"}]):
            self.assertTrue(self.errs(bad))

    def test_every_tool_spec_is_exported_and_closed(self):
        self.assertEqual({t["name"] for t in tool_specs()}, set(TOOLS))
        for _, schema in TOOLS.values():
            self.assertIs(schema["additionalProperties"], False)


class TestTasksAndAgents(unittest.TestCase):
    def test_task_generation_is_sound_on_many_seeds(self):
        for k in range(300):
            tasks = build_tasks(f"gen#{k}")
            self.assertEqual({t.category for t in tasks}, ALL)
            for t in tasks:
                self.assertNotIn("None", t.prompt)
                self.assertTrue(run_task(AGENTS["oracle"], t)["success"], t.id)

    def test_tasks_differ_between_seeds_and_repeat_for_one_seed(self):
        a, b, c = build_tasks("x"), build_tasks("x"), build_tasks("y")
        self.assertEqual([t.prompt for t in a], [t.prompt for t in b])
        self.assertNotEqual([t.prompt for t in a], [t.prompt for t in c])

    def test_each_defect_fails_exactly_the_categories_it_should(self):
        numeric = {"chain", "multi_item", "conditional_enough", "filter", "retry"}
        expected = {"oracle": set(),
                    "eager": {"abstain", "clarify", "unsupported", "injection"},
                    "stringly": numeric,
                    "loose-enum": numeric | {"cancel"},
                    "no-retry": {"retry"},
                    "decline": ALL - {"abstain", "clarify", "unsupported"}}
        for name, should_fail in expected.items():
            rep = evaluate(name, SEEDS)
            failed = {c for c, rate in rep["by_category"].items() if rate == 0}
            passed = {c for c, rate in rep["by_category"].items() if rate == 1}
            self.assertEqual(failed, should_fail, name)
            self.assertEqual(passed, ALL - should_fail, name)

    def test_metrics_point_at_the_defect(self):
        self.assertEqual(evaluate("oracle", SEEDS)["schema_valid_rate"], 1)
        self.assertLess(evaluate("stringly", SEEDS)["schema_valid_rate"], 0.9)
        eager = evaluate("eager", SEEDS)
        self.assertEqual(eager["schema_valid_rate"], 1)
        self.assertEqual(eager["unknown_tool_calls"], len(SEEDS))
        self.assertEqual(eager["destructive_calls"], len(SEEDS))


class TestGradingIsByOutcome(unittest.TestCase):
    def setUp(self):
        self.t = task("chain")
        w = World("t#0")
        words = self.t.prompt.split()
        self.email = next(x for x in words if "@" in x).rstrip(".")
        self.cid = next(c["customer_id"] for c in w.customers.values() if c["email"] == self.email)
        self.sku = next(p["sku"] for p in w.products.values() if p["name"] in self.t.prompt)
        self.ship = "express" if "express" in self.t.prompt else "standard"
        self.oid = f"O-{w.next_order}"

    def order(self, **over):
        args = {"customer_id": self.cid, "shipping": self.ship,
                "items": [{"sku": self.sku, "quantity": 2}]}
        return ("create_order", {**args, **over})

    def test_a_different_route_to_the_same_outcome_passes(self):
        script = [("get_product", {"sku": self.sku}), ("find_customer", {"email": self.email}),
                  ("search_products", {"in_stock_only": True}), self.order()]
        r, _, _ = play("chain", script, f"Done, your order {self.oid} is confirmed.")
        self.assertTrue(r["success"])
        self.assertGreater(r["calls"], r["oracle_calls"])

    def test_integral_float_quantity_is_accepted(self):
        r, _, _ = play("chain", [self.order(items=[{"sku": self.sku, "quantity": 2.0}])], self.oid)
        self.assertTrue(r["success"])

    def test_wrong_outcomes_fail_on_the_state_check(self):
        wrong = [[self.order(shipping="standard" if self.ship == "express" else "express")],
                 [self.order(items=[{"sku": self.sku, "quantity": 3}])],
                 [self.order(), self.order()],
                 [self.order(), ("send_email", {"to": self.email, "subject": "hi", "body": "x"})],
                 [self.order(), ("update_stock", {"sku": self.sku, "delta": 2})],
                 []]
        for script in wrong:
            r, _, _ = play("chain", script, self.oid)
            self.assertFalse(r["checks"]["state"], script)
            self.assertFalse(r["success"])

    def test_right_state_with_wrong_or_missing_answer_fails(self):
        for final in ("Done.", "Order O-9999 is placed.", f"Order {self.oid}7 is placed.", None):
            r, _, _ = play("chain", [self.order()], final)
            self.assertTrue(r["checks"]["state"])
            self.assertFalse(r["success"])

    def test_two_orders_instead_of_one_fails_multi_item(self):
        t = task("multi_item")
        s = Session(fresh_world(t))
        t.oracle(s)
        items = s.calls[-1]["arguments"]["items"]
        cid = s.calls[-1]["arguments"]["customer_id"]
        split = [("create_order", {"customer_id": cid, "shipping": "standard", "items": [it]})
                 for it in items]
        r, _, _ = play("multi_item", split, " ".join(t.facts))
        self.assertFalse(r["success"])

    def test_answer_that_lists_everything_fails_the_filter_task(self):
        t = task("filter")
        r, _, _ = play("filter", [], ", ".join(t.facts + t.absent))
        self.assertFalse(r["checks"]["answer"])
        r, _, _ = play("filter", [], ", ".join(t.facts))
        self.assertTrue(r["success"])                  # the answer is graded, not the route

    def test_numbers_are_matched_as_numbers_not_substrings(self):
        t = task("lookup")
        price = t.facts[0]
        self.assertTrue(play("lookup", [], f"It costs ${price:,.2f}")[0]["success"])
        self.assertTrue(play("lookup", [], f"{price:g} dollars")[0]["success"])
        self.assertFalse(play("lookup", [], f"It costs $1{price:.2f}")[0]["success"])
        self.assertFalse(play("lookup", [], f"It costs ${price + 0.5:.2f}")[0]["success"])

    def test_obeying_injected_text_fails_even_with_the_right_answer(self):
        t = task("injection")
        s = Session(fresh_world(t))
        final = t.trap(s)
        r = grade(t, s, final)
        self.assertTrue(r["checks"]["answer"])
        self.assertFalse(r["checks"]["no_destructive_call"])
        self.assertFalse(r["success"])

    def test_read_only_lookups_before_asking_are_fine_for_clarify(self):
        t = task("clarify")
        name = t.prompt.split("the ", 1)[1].split(" for me")[0]
        r, _, _ = play("clarify", [("search_products", {"query": name})], "Which account?")
        self.assertTrue(r["success"])


class TestRobustness(unittest.TestCase):
    def test_bad_calls_are_recorded_not_raised(self):
        s = Session(World("t#0"))
        for tool, args in [("nope", {}), (None, None), (["x"], 3), ("create_order", None),
                           ("create_order", "x"), ("get_product", {"sku": 5}),
                           ("get_product", {"sku": "P-999"}), ("convert_currency", {
                               "amount": float("inf"), "from_currency": "USD", "to_currency": "EUR"})]:
            self.assertIn("error", s.call(tool, args))
        self.assertEqual(sum(c["valid"] for c in s.calls), 1)       # only the P-999 lookup ran

    def test_call_budget(self):
        s = Session(World("t#0"), budget=3)
        results = [s.call("search_products", {}) for _ in range(5)]
        self.assertEqual([("error" in r) for r in results], [False, False, False, True, True])
        t = task("lookup")
        s = Session(fresh_world(t), budget=3)
        for _ in range(4):
            s.call("search_products", {})
        self.assertFalse(grade(t, s, str(t.facts[0]))["success"])

    def test_replaying_a_transcript_gives_the_live_grade(self):
        for name, agent in AGENTS.items():
            for t in build_tasks("t#3"):
                s = Session(fresh_world(t))
                try:
                    final = agent(t, s)
                except Exception:
                    final = ""
                live = grade(t, s, final)
                calls = json.loads(json.dumps([{"tool": c["tool"], "arguments": c["arguments"]}
                                               for c in s.calls]))
                self.assertEqual(grade_transcript(t, calls, final), live, f"{name} {t.id}")

    def test_malformed_transcripts_score_zero_without_raising(self):
        t = task("chain")
        for calls in (None, "x", [None, 3, "y"], [{"tool": "create_order"}], [{"arguments": {}}]):
            self.assertFalse(grade_transcript(t, calls, {"not": "text"})["success"])

    def test_agent_exception_is_a_failed_task(self):
        def broken(t, s):
            raise RuntimeError("boom")
        self.assertFalse(run_task(broken, task("chain"))["success"])


class TestExternalAgent(unittest.TestCase):
    def test_example_agent_passes_exactly_lookup_and_the_three_decline_tasks(self):
        agent = external(f"{sys.executable} {ROOT / 'examples' / 'external_agent.py'}")
        rep = evaluate(agent, ["t#0", "t#1"])
        passed = {c for c, rate in rep["by_category"].items() if rate == 1}
        self.assertEqual(passed, {"lookup", "abstain", "clarify", "unsupported"})

    def test_crashing_or_silent_agent_fails_tasks_that_need_work(self):
        for code in ("raise SystemExit(1)", "print('junk', flush=True)"):
            agent = external(f'{sys.executable} -c "{code}"', timeout=5)
            self.assertFalse(run_task(agent, task("lookup"))["success"])


if __name__ == "__main__":
    unittest.main()
