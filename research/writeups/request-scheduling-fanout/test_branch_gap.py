"""Fast proofs for factorial configuration and per-request placement enforcement."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))
import branch_gap

spec = importlib.util.spec_from_file_location("fanout_runner", HERE / "run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class BranchGapTest(unittest.TestCase):
    def test_factorial_configs_and_isolated_environments(self):
        with tempfile.TemporaryDirectory() as tmp:
            study = Path(tmp)
            args = SimpleNamespace(prefix_caching=True, rate=4, binary=Path("/bin/true"), branch_gap_seconds=20)
            for policy in ("fcfs", *sorted(branch_gap.POLICIES)):
                template = {"serving": {"engine": {}, "scheduler": {}, "router": {}}}
                plan = SimpleNamespace(commands=(("prepare",), ("build",), ("blis", "replay"), ("verify",)))
                with patch.dict(os.environ, {"BLIS_CATALOG": tmp, "BLIS_REGISTRY": tmp,
                                             "BLIS_RESEARCH_INSTANCE_LABELS": "poison"}), \
                     patch.object(runner.cohort.oi, "template", return_value=template), \
                     patch.object(runner, "prepare", return_value=plan), \
                     patch.object(runner, "replace", side_effect=lambda p, **kw: SimpleNamespace(**kw)), \
                     patch.object(runner, "execute", return_value=0) as execute:
                    runner.run(study, study / "input.jsonl", 42, policy, args)
                    command = execute.call_args.args[0].commands[2]
                    self.assertEqual(command[:5], ("env", "-u", branch_gap.ENV_KEYS[0], "-u", branch_gap.ENV_KEYS[1]))
                    self.assertEqual(os.environ[branch_gap.ENV_KEYS[0]], "poison")
                config = json.loads((study / f"{policy}-s42.json").read_text())
                reserved = policy in branch_gap.RESERVED
                self.assertEqual(Path(config["serving"]["router"]["endpoint_picker_config"]).name,
                                 "jsq-3tier.yaml" if reserved else "jsq.yaml")
                self.assertEqual(config["serving"]["scheduler"], {"name": "fcfs"})
                self.assertEqual("epp_flags" in config["serving"]["router"], reserved)
                self.assertEqual("--research-branch-gap-manifest" in command, policy != "fcfs")
                self.assertEqual("--research-branch-gap-priority" in command, policy in branch_gap.PRIORITY)
                self.assertEqual(any(x.startswith(branch_gap.ENV_KEYS[0] + "=") for x in command), reserved)

    def test_reserved_placement_checked_by_request(self):
        work = {"requests": [{"request_id": "a", "routing_class": "P1", "routing_branch_gap_boosted": True},
                             {"request_id": "b", "routing_class": "P3", "routing_branch_gap_boosted": False}]}
        metrics = {"requests": [{"requestID": "a", "handled_by": "instance_0"},
                                {"requestID": "b", "handled_by": "instance_2"}]}
        self.assertEqual(branch_gap.verify_placements(work, metrics, True)["ordinary_reserved_placements"], 0)
        metrics["requests"][1]["handled_by"] = "instance_1"
        with self.assertRaisesRegex(ValueError, "Ordinary P3"):
            branch_gap.verify_placements(work, metrics, True)
        self.assertEqual(branch_gap.verify_placements(work, metrics, False)["ordinary_reserved_placements"], 1)

    def test_admission_priority_and_readmission_conservation(self):
        work = {"requests": [{"request_id": "a"}, {"request_id": "b"}]}
        metrics = {"preemption_count": 1}
        row = {"request_id": "b", "fifo_request_id": "a", "now_us": 1,
               "candidate_count": 2, "boosted": True, "fifo_boosted": False}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.jsonl"
            rows = [row, dict(row, request_id="a", boosted=False), dict(row, request_id="a", boosted=False)]
            path.write_text("".join(json.dumps(r) + "\n" for r in rows))
            self.assertEqual(branch_gap.verify_admissions(path, work, metrics, True)["admissions"], 3)
            with self.assertRaisesRegex(ValueError, "priority/FIFO"):
                branch_gap.verify_admissions(path, work, metrics, False)
            metrics["preemption_count"] = 0
            with self.assertRaisesRegex(ValueError, "readmissions"):
                branch_gap.verify_admissions(path, work, metrics, True)


if __name__ == "__main__":
    unittest.main()
