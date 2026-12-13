"""Read stages, convergence and mesh growth from the logs of a running OpenFOAM case."""

from math import isfinite
from os import SEEK_END
from pathlib import Path
import re
from threading import Lock
from time import time

from .history import RESIDUAL
from .surface_preview import latest_preview


MESH_STAGES = (("surfaceCheck", "Check the STL surface"), ("blockMesh", "Build the background grid"),
               ("snappyHexMesh", "Fit the mesh to the building"), ("checkMesh", "Check mesh quality"))
SOLVE_STAGES = (("blockMesh", "Build the mesh"), ("checkMesh", "Check mesh quality"), ("groundCentres", "Locate the ground faces"),
                ("decomposePar", "Split the mesh between processors"), ("simpleFoam", "Solve the flow"),
                ("reconstructPar", "Gather the parallel result"), ("foamToVTK", "Sample surface pressure"),
                ("foamToVTK.inlet", "Sample the approach flow"))
REPORT_STAGE = {"mesh": ("report", "Record the checked mesh"), "solve": ("report", "Check the result and write the report")}
STARTING = "Starting OpenFOAM"
RESIDUAL_LABELS = ("Velocity U", "Pressure p", "Turbulence")
TIME = re.compile(rb"^Time[ \t]*=[ \t]*(\d{1,12})[ \t]*$", re.MULTILINE)
EXECUTION = re.compile(r"ExecutionTime = ([0-9.eE+-]+) s")
FORCE = re.compile(r"forces buildingLoads write:\s+Sum of forces\s+Total\s*:\s*\(([^)]*)\)")
CELLS = re.compile(rb"cells:\s*(\d{1,12})")
BLOCK_CELLS = re.compile(rb"nCells:\s*(\d{1,12})")
SNAPPY_PHASES = ((b"Layer addition phase", "Adding wall layers"), (b"Morphing phase", "Snapping to the surface"),
                 (b"Refinement phase", "Refining near the building"))
READ_LIMIT = 8 * 1024 * 1024
LOG_LINES = 10
LOG_WIDTH = 160
RATE_WINDOW = 20
CELL_HISTORY = 400
SOLVER_SHARE = 0.9


def finite(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if isfinite(value) else None


def modified(path: Path) -> float | None:
    try:
        return None if path.is_symlink() or not path.is_file() else path.stat().st_mtime
    except OSError:
        return None


def ended(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, SEEK_END)
            stream.seek(max(0, size - 512))
            return b"\nEnd\n" in b"\n" + stream.read(512)
    except OSError:
        return False


def log_tail(path: Path) -> list[str]:
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, SEEK_END)
            stream.seek(max(0, size - 4096))
            text = stream.read(4096).decode("utf-8", "replace")
    except OSError:
        return []
    lines = [line.rstrip() for line in text.split("\n")[1 if size > 4096 else 0:]]
    lines = ["".join(character for character in line if character.isprintable())[:LOG_WIDTH] for line in lines if line.strip()]
    return lines[-LOG_LINES:]


class Tail:
    def __init__(self) -> None:
        self.offset = 0

    def read(self, path: Path) -> bytes:
        try:
            if path.is_symlink():
                return b""
            with path.open("rb") as stream:
                size = stream.seek(0, SEEK_END)
                if size < self.offset:
                    self.offset = 0
                stream.seek(self.offset)
                data = stream.read(min(size - self.offset, READ_LIMIT))
        except OSError:
            return b""
        self.offset += len(data)
        return data


class SolverHistory:
    def __init__(self, direction: tuple[float, float]) -> None:
        self.direction = direction
        self.tail = Tail()
        self.rest = b""
        self.rows: list[list[float | None]] = []
        self.clock: list[tuple[int, float]] = []

    def update(self, log: Path) -> None:
        data = self.rest + self.tail.read(log)
        marks = list(TIME.finditer(data))
        if not marks:
            self.rest = data[-64:]
            return
        finished = b"\nEnd\n" in data[marks[-1].end():]
        complete = marks if finished else marks[:-1]
        for index, mark in enumerate(complete):
            stop = marks[index + 1].start() if index + 1 < len(marks) else len(data)
            self.add(int(mark[1]), data[mark.end():stop].decode("utf-8", "replace"))
        self.rest = b"" if finished else data[marks[-1].start():]

    def add(self, iteration: int, section: str) -> None:
        residuals = {name: finite(value) for name, value in RESIDUAL.findall(section)}
        velocity = [residuals.get(name) for name in ("Ux", "Uy", "Uz")]
        turbulence = [value for name, value in residuals.items() if name in ("k", "epsilon", "omega")]
        groups = (velocity, [residuals.get("p")], turbulence)
        if any(not group or any(value is None or value < 0 for value in group) for group in groups):
            return
        if self.rows and iteration <= self.rows[-1][0]:
            return
        force = None
        match = FORCE.search(section)
        if match is not None:
            parts = [finite(part) for part in match[1].split()]
            if len(parts) == 3 and None not in parts:
                force = (parts[0] * self.direction[0] + parts[1] * self.direction[1]) / 1000
        self.rows.append([iteration, *(max(group) for group in groups), force])
        execution = EXECUTION.findall(section)
        seconds = finite(execution[-1]) if execution else None
        if seconds is not None:
            self.clock = [*self.clock[-RATE_WINDOW:], (iteration, seconds)]

    def remaining(self, target: int) -> float | None:
        if len(self.clock) < 2:
            return None
        (first, start), (last, stop) = self.clock[0], self.clock[-1]
        if last <= first or stop < start:
            return None
        return max(0.0, (target - last) * (stop - start) / (last - first))


class MeshHistory:
    def __init__(self) -> None:
        self.tails = {name: Tail() for name in ("blockMesh", "snappyHexMesh", "checkMesh")}
        self.cells: list[int] = []
        self.phase = ""

    def update(self, case: Path) -> None:
        block = BLOCK_CELLS.findall(self.tails["blockMesh"].read(case / "log.blockMesh"))
        counts = [int(value) for value in block[-1:]]
        snappy = self.tails["snappyHexMesh"].read(case / "log.snappyHexMesh")
        counts += [int(value) for value in CELLS.findall(snappy)]
        position = -1
        for marker, label in SNAPPY_PHASES:
            found = snappy.rfind(marker)
            if found > position:
                position, self.phase = found, label
        counts += [int(value) for value in CELLS.findall(self.tails["checkMesh"].read(case / "log.checkMesh"))[-1:]]
        for count in counts:
            if not self.cells or count != self.cells[-1]:
                self.cells.append(count)
        del self.cells[:-CELL_HISTORY]


def stage_progress(stages: list[dict], key: str, done: int | None, total: int | None, share: float = SOLVER_SHARE) -> float | None:
    keys = [stage["key"] for stage in stages]
    if key not in keys:
        return None
    index = keys.index(key)
    state = stages[index]["state"]
    if state == "pending":
        return None
    if state == "active":
        return round(share * min(1.0, (done or 0) / total), 4) if total else 0.0
    later = stages[index + 1:]
    passed = sum(stage["state"] == "done" for stage in later) / len(later) if later else 1.0
    return round(share + (1 - share) * passed, 4)


class RunMonitor:
    def __init__(self, case: Path, operation: str, ranks: int, target: int, direction: tuple[float, float],
                 *, meshes_first: bool = False, started: float | None = None) -> None:
        self.case = case
        self.kind = "mesh" if operation == "mesh" else "solve"
        self.ranks = ranks
        self.target = target
        self.meshes_first = meshes_first
        self.started = time() if started is None else started
        self.lock = Lock()
        self.solver = SolverHistory(direction)
        self.mesh = MeshHistory()

    def stage_names(self) -> list[tuple[str, str]]:
        if self.kind == "mesh":
            return list(MESH_STAGES)
        imported = (self.case / "stl-mesh.json").is_file()
        wanted = {"simpleFoam", "foamToVTK.inlet"}
        if not imported:
            wanted |= {"blockMesh", "checkMesh"}
        if self.ranks > 1:
            wanted |= {"decomposePar", "reconstructPar"}
        if imported or not (self.case / ".windforma-empty-abl").is_file():
            wanted.add("foamToVTK")
        if (self.case / "log.groundCentres").is_file():
            wanted.add("groundCentres")
        solve = [(name, label) for name, label in SOLVE_STAGES if name in wanted]
        return [*MESH_STAGES, *solve] if self.meshes_first else solve

    def stages(self, now: float) -> list[dict]:
        names = self.stage_names()
        times = [modified(self.case / f"log.{name}") for name, _ in names]
        times = [None if stamp is not None and stamp < self.started - 2 else stamp for stamp in times]
        latest = max((index for index, stamp in enumerate(times) if stamp is not None), default=-1)
        complete = latest == len(names) - 1 and ended(self.case / f"log.{names[-1][0]}")
        rows = []
        begun = self.started
        for index, ((name, label), stamp) in enumerate(zip(names, times, strict=True)):
            if name == "decomposePar":
                label = f"Split the mesh between {self.ranks} processors"
            if index < latest or (complete and index == latest):
                state, seconds = "done", max(0.0, (stamp or begun) - begun)
            elif index == latest or (latest == -1 and index == 0):
                state, seconds = "active", max(0.0, now - begun)
            else:
                state, seconds = "pending", None
            rows.append({"key": name, "label": label, "state": state, "seconds": seconds})
            if stamp is not None:
                begun = max(begun, stamp)
        key, label = REPORT_STAGE[self.kind]
        rows.append({"key": key, "label": label, "state": "active" if complete else "pending",
                     "seconds": max(0.0, now - begun) if complete else None})
        return rows

    def snapshot(self, since: int = 0) -> dict:
        with self.lock:
            now = time()
            stages = self.stages(now)
            active = next((stage for stage in stages if stage["state"] == "active"), stages[0])
            waiting = active is stages[0] and modified(self.case / f"log.{active['key']}") is None
            report = {"state": "running", "operation": self.kind, "message": STARTING if waiting else active["label"],
                      "stage": active["key"], "stages": stages, "elapsed_s": now - self.started, "iteration": None,
                      "progress": None}
            if active["key"] != "report":
                report["log"] = {"name": f"log.{active['key']}", "lines": log_tail(self.case / f"log.{active['key']}")}
            if any(stage["key"] in ("blockMesh", "snappyHexMesh") for stage in stages):
                self.mesh.update(self.case)
            if self.mesh.cells:
                report["mesh"] = {"cells": self.mesh.cells[-1], "history": list(self.mesh.cells),
                                  "phase": self.mesh.phase if active["key"] == "snappyHexMesh" else ""}
            if self.kind == "solve":
                self.solver.update(self.case / "log.simpleFoam")
                rows = self.solver.rows
                report["target"] = self.target
                report["iteration"] = int(rows[-1][0]) if rows else None
                report["progress"] = stage_progress(stages, "simpleFoam", report["iteration"], self.target)
                report["remaining_s"] = self.solver.remaining(self.target) if active["key"] == "simpleFoam" else None
                report["residuals"] = {"labels": list(RESIDUAL_LABELS),
                                       "rows": [row[:4] for row in rows if row[0] > since]}
                forces = [[row[0], row[4]] for row in rows if row[0] > since and row[4] is not None]
                if forces or any(row[4] is not None for row in rows[-1:]):
                    report["force"] = {"label": "Along-wind force", "unit": "kN", "rows": forces}
                sample = latest_preview(self.case, report["iteration"])
                if sample is not None:
                    report["preview"] = {"iteration": sample}
            return report

    def summary(self) -> dict:
        report = self.snapshot(since=10**12)
        stages = report["stages"]
        step = 1 + next(index for index, stage in enumerate(stages) if stage["key"] == report["stage"])
        solving = report["stage"] == "simpleFoam" and report["iteration"]
        return {"title": report["message"], "fraction": report["progress"],
                "detail": (f'{report["iteration"]:,} / {self.target:,} iterations' if solving
                           else f"Step {step} of {len(stages)}")}


class StudyMonitor:
    def __init__(self, cases: list[tuple[Path, str, int, int, tuple[float, float]]], imported: bool) -> None:
        self.cases = cases
        self.imported = imported
        self.started = time()
        self.lock = Lock()
        self.current: tuple[int, RunMonitor] | None = None

    def finished(self, case: Path) -> float | None:
        stamp = modified(case / ("stl-summary.json" if self.imported else "summary.json"))
        if stamp is None or (self.imported and modified(case / "log.foamToVTK.inlet") is None):
            return None
        return stamp

    def snapshot(self, since: int = 0) -> dict:
        with self.lock:
            now = time()
            stamps = [self.finished(case) for case, *_ in self.cases]
            active = next((index for index, stamp in enumerate(stamps) if stamp is None), None)
            begun = self.started
            rows = []
            for index, ((case, label, *_), stamp) in enumerate(zip(self.cases, stamps, strict=True)):
                if stamp is not None:
                    state, seconds = "done", stamp - begun if stamp >= self.started else None
                    begun = max(begun, stamp)
                elif index == active:
                    state, seconds = "active", now - begun
                else:
                    state, seconds = "pending", None
                rows.append({"key": case.name, "label": label, "state": state, "seconds": seconds})
            done = sum(stamp is not None for stamp in stamps)
            report = {"state": "running", "operation": "study", "elapsed_s": now - self.started, "directions": rows,
                      "study": {"done": done, "total": len(self.cases)}}
            if active is None:
                self.current = None
                return {**report, "message": "Recording the study", "stage": "report", "iteration": None, "progress": 1.0}
            case, label, ranks, target, direction = self.cases[active]
            if self.current is None or self.current[0] != active:
                started = max([self.started, *(stamp for stamp in stamps if stamp is not None)])
                self.current = active, RunMonitor(case, "solve", ranks, target, direction, meshes_first=self.imported,
                                                  started=started)
            inner = self.current[1].snapshot(since)
            return {**inner, **report, "series": case.name, "message": f'{label} · {inner["message"]}',
                    "study": {**report["study"], "label": label},
                    "progress": round((done + (inner["progress"] or 0.0)) / len(self.cases), 4)}

    def summary(self) -> dict:
        report = self.snapshot(since=10**12)
        study = report["study"]
        return {"title": report["message"], "fraction": report["progress"],
                "detail": f'{study["done"]} of {study["total"]} directions done'}
