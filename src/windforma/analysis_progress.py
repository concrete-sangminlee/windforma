"""Keep the stage and time-step progress of OpenSees analyses started from the workspace."""

from collections import OrderedDict
import re
from threading import Lock
from time import monotonic

from .run_monitor import stage_progress


KEY = re.compile(r"[0-9a-f]{32}")
LIMIT = 8
TRANSIENT_SHARE = 0.85
RECORD_STAGE = "record-"
ESTIMATE_FROM = 0.03
STARTING = "Starting OpenSees"
MODEL = ("model", "Check the frame and its vibration modes")
REFERENCE = ("reference", "Solve independently and exactly, and settle the time step")
REPORT = ("report", "Compare the solutions and collect the results")
GUST_STAGES = (("transfer", "Verify the story load transfer"), MODEL, REFERENCE,
               ("transient", "Step through the wind record in OpenSees"), REPORT)


def ground_stages(scaled: bool, gravity: bool = False) -> tuple[tuple[str, str], ...]:
    weight = (("gravity", "Put the building weight on the columns and check the P-Δ stiffness"),) if gravity else ()
    scaling = (("scaling", "Scale the record to the design spectrum"),) if scaled else ()
    return (MODEL, *weight, *scaling, REFERENCE, ("transient", "Step through the earthquake record in OpenSees"),
            ("members", "Find the largest force of every column and beam and compare it with the OpenSees record"),
            ("spectrum", "Calculate the response spectrum"), REPORT)


CRACKED = (("cracked", "Repeat the sway with cracked concrete sections for the story drift"),)


def spectrum_stages(gravity: bool = False, loads: bool = False, cracked: bool = False) -> tuple[tuple[str, str], ...]:
    weight = (("gravity", "Put the building weight on the columns and check the P-Δ stiffness"),) if gravity else ()
    combined = (("loads", "Put the dead, live and roof live loads on the beams and check every story"),) if loads else ()
    return (MODEL, *weight, ("modes", "Read the design spectrum at every vibration period and combine the modes"),
            ("verification", "Load the frame in OpenSees with the forces of each mode"),
            ("members", "Read the forces of every column and beam in each mode and check them against the floors"),
            ("torsion", "Move the seismic force by 5 % of the plan and check the twist in OpenSees"),
            *(CRACKED if cracked else ()), *combined, REPORT)


def suite_stages(names: list[str], loads: bool = False, cracked: bool = False) -> tuple[tuple[str, str], ...]:
    combined = (("loads", "Put the dead, live and roof live loads on the beams and check every story"),) if loads else ()
    first = (("cracked", "Set the frame up with cracked concrete sections for the story drift"),) if cracked else ()
    return (*first, *((f"{RECORD_STAGE}{index}", f"Record {index} of {len(names)} · {name}") for index, name in enumerate(names, 1)),
            ("statistics", "Take the mean and the largest response of the suite"),
            ("torsion", "Move the seismic force by 5 % of the plan and check the twist in OpenSees"), *combined,
            ("report", "Collect the results"))


def suite_progress(run: dict, stages: list[dict]) -> float:
    records = [stage for stage in stages if stage["key"].startswith(RECORD_STAGE)]
    inner = 0.0
    parts = [name for name, _ in run["parts"]]
    if str(run["stage"]).startswith(RECORD_STAGE) and run["part"] in parts:
        position = parts.index(run["part"])
        states = [{"key": name, "state": "done" if index < position else "active" if index == position else "pending"}
                  for index, name in enumerate(parts)]
        inner = stage_progress(states, "transient", run["done"], run["total"], TRANSIENT_SHARE) or 0.0
    return round((sum(stage["state"] == "done" for stage in records) + inner) / len(records), 4)


class AnalysisProgress:
    def __init__(self) -> None:
        self.lock = Lock()
        self.runs: OrderedDict[str, dict] = OrderedDict()

    def watch(self, key: str, stages: tuple[tuple[str, str], ...], parts: tuple[tuple[str, str], ...] = ()):
        if KEY.fullmatch(key) is None:
            return None
        with self.lock:
            self.runs.pop(key, None)
            while len(self.runs) >= LIMIT:
                self.runs.popitem(last=False)
            self.runs[key] = {"stages": stages, "parts": parts, "stage": None, "part": None, "done": None, "total": None,
                              "started": monotonic(), "begun": {}, "finished": False}
        return lambda record: self.update(key, record)

    def update(self, key: str, record: dict) -> None:
        stage, part, done, total = record.get("stage"), record.get("part"), record.get("done"), record.get("total")
        with self.lock:
            run = self.runs.get(key)
            if run is None or not isinstance(stage, str) or stage not in dict(run["stages"]):
                return
            counted = type(done) is int and type(total) is int and 0 <= done <= total and total > 0
            run.update(stage=stage, part=part if part in dict(run["parts"]) else None, done=done if counted else None,
                       total=total if counted else None)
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
            return {"state": "finished", "message": "The analysis is ready"}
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
        if run["parts"]:
            report["progress"] = suite_progress(run, stages) if current >= 0 else None
            if run["part"]:
                report["message"] = dict(run["parts"])[run["part"]]
            if report["progress"] and ESTIMATE_FROM <= report["progress"] < 1:
                report["remaining_s"] = report["elapsed_s"] * (1 - report["progress"]) / report["progress"]
        stepping = run["part"] if run["parts"] else run["stage"]
        if stepping == "transient" and run["total"]:
            report["count"] = {"label": "Time step", "done": run["done"], "total": run["total"]}
            spent = now - run["begun"].get("transient", now)
            if not run["parts"] and run["done"] and spent > 0.5:
                report["remaining_s"] = spent * (run["total"] - run["done"]) / run["done"]
        return report


PROGRESS = AnalysisProgress()
