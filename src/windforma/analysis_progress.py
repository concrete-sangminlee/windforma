"""Keep the stage and time-step progress of OpenSees analyses started from the workspace."""

from collections import OrderedDict
import re
from threading import Lock
from time import monotonic

from .run_monitor import stage_progress


KEY = re.compile(r"[0-9a-f]{32}")
LIMIT = 8
TRANSIENT_SHARE = 0.85
STARTING = "Starting OpenSees"
MODEL = ("model", "Check the frame and its vibration modes")
CHECKS = (("newmark", "Repeat with an independent Newmark solution"), ("exact", "Compare with the exact modal solution"))
REPORT = ("report", "Collect the results")
GUST_STAGES = (("transfer", "Verify the story load transfer"), MODEL, ("transient", "Step through the wind record in OpenSees"),
               *CHECKS, REPORT)


def ground_stages(scaled: bool, gravity: bool = False) -> tuple[tuple[str, str], ...]:
    weight = (("gravity", "Put the building weight on the columns and check the P-Δ stiffness"),) if gravity else ()
    scaling = (("scaling", "Scale the record to the design spectrum"),) if scaled else ()
    return (MODEL, *weight, *scaling, ("transient", "Step through the earthquake record in OpenSees"), *CHECKS,
            ("spectrum", "Calculate the response spectrum"), REPORT)


class AnalysisProgress:
    def __init__(self) -> None:
        self.lock = Lock()
        self.runs: OrderedDict[str, dict] = OrderedDict()

    def watch(self, key: str, stages: tuple[tuple[str, str], ...]):
        if KEY.fullmatch(key) is None:
            return None
        with self.lock:
            self.runs.pop(key, None)
            while len(self.runs) >= LIMIT:
                self.runs.popitem(last=False)
            self.runs[key] = {"stages": stages, "stage": None, "done": None, "total": None, "started": monotonic(),
                              "begun": {}, "finished": False}
        return lambda record: self.update(key, record)

    def update(self, key: str, record: dict) -> None:
        stage, done, total = record.get("stage"), record.get("done"), record.get("total")
        with self.lock:
            run = self.runs.get(key)
            if run is None or not isinstance(stage, str) or stage not in dict(run["stages"]):
                return
            counted = type(done) is int and type(total) is int and 0 <= done <= total and total > 0
            run.update(stage=stage, done=done if counted else None, total=total if counted else None)
            run["begun"].setdefault(stage, monotonic())

    def finish(self, key: str, completed: bool) -> None:
        with self.lock:
            if key in self.runs and completed:
                self.runs[key]["finished"] = True
            else:
                self.runs.pop(key, None)

    def status(self, key: str) -> dict:
        with self.lock:
            run = self.runs.get(key)
            run = None if run is None else {**run, "begun": dict(run["begun"])}
        if run is None:
            return {"state": "idle"}
        if run["finished"]:
            return {"state": "finished", "message": "The time history is ready"}
        now = monotonic()
        keys = [name for name, _ in run["stages"]]
        current = keys.index(run["stage"]) if run["stage"] in keys else -1
        stages = []
        for index, (name, label) in enumerate(run["stages"]):
            state = "done" if index < current else "active" if index == current else "pending"
            begun = run["begun"].get(name)
            later = [run["begun"][other] for other in keys[index + 1:] if other in run["begun"]]
            seconds = None if begun is None or state == "pending" else (now if state == "active" or not later else later[0]) - begun
            stages.append({"key": name, "label": label, "state": state, "seconds": seconds})
        report = {"state": "running", "operation": "analysis", "message": stages[current]["label"] if current >= 0 else STARTING,
                  "stage": run["stage"], "stages": stages, "elapsed_s": now - run["started"], "remaining_s": None,
                  "progress": stage_progress(stages, "transient", run["done"], run["total"], TRANSIENT_SHARE)}
        if run["stage"] == "transient" and run["total"]:
            report["count"] = {"label": "Time step", "done": run["done"], "total": run["total"]}
            spent = now - run["begun"]["transient"]
            if run["done"] and spent > 0.5:
                report["remaining_s"] = spent * (run["total"] - run["done"]) / run["done"]
        return report


PROGRESS = AnalysisProgress()
