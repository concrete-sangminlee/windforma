"""Dispatch one local workspace solver at a time."""

from html import escape
from os import SEEK_END
from pathlib import Path
import re
from subprocess import CalledProcessError
from threading import Lock, Thread
from xml.etree.ElementTree import ParseError

from .box_solver import BOX_SOLVE_MARKER, solve_prepared_box
from .config import Job
from .provenance import CASE_FILES
from .stl_provenance import record_snapshot, verify_snapshot


BOX_SNAPSHOT = ".windforma-workspace-box.json"
BOX_FILES = (*CASE_FILES, "run-openfoam.sh")
STL_PREPARATION = ".windforma-workspace-stl.json"
STL_PREPARATION_FILES = (
    "inputs.json", "geometry-source.stl", "geometry-import.json", "stl-mesh.json", "mesh-stl.sh",
    "system/blockMeshDict", "system/controlDict", "system/snappyHexMeshDict", "system/fvSchemes", "system/fvSolution",
    "constant/triSurface/building.stl",
)
ITERATION_LINE = re.compile(rb"Time\s*=\s*(\d+)\s*")


def record_workspace_box(case: Path) -> None:
    record_snapshot(case, BOX_SNAPSHOT, BOX_FILES)


def record_workspace_stl(case: Path) -> None:
    record_snapshot(case, STL_PREPARATION, STL_PREPARATION_FILES)


def verify_workspace_box(case: Path) -> None:
    if (case / BOX_SOLVE_MARKER).exists():
        raise ValueError("이미 계산을 시도한 케이스입니다. 기존 파일을 보존하고 새 케이스를 준비하세요.")
    for folder in ("0", "constant", "system"):
        path = case / folder
        expected = {filename.split("/", 1)[1] for filename in CASE_FILES if filename.startswith(f"{folder}/")}
        if (path.is_symlink() or not path.is_dir() or {item.name for item in path.iterdir()} != expected
                or any(not item.is_file() or item.is_symlink() for item in path.iterdir())):
            raise ValueError("준비한 OpenFOAM 입력 파일이 변경됐습니다. 원본을 복구하거나 새 케이스를 만드세요.")
    for filename in (BOX_SNAPSHOT, "inputs.json", "run-openfoam.sh"):
        path = case / filename
        if not path.is_file() or path.is_symlink():
            raise ValueError("작업 공간에서 준비한 직육면체 케이스만 실행할 수 있습니다.")
    if verify_snapshot(case, BOX_SNAPSHOT, BOX_FILES, "preparation", "box inputs")["status"] != "verified":
        raise ValueError("격자 입력 파일의 체크섬을 확인할 수 없습니다.")


def latest_solver_iteration(log: Path) -> int | None:
    if log.is_symlink():
        return None
    try:
        with log.open("rb") as stream:
            size = stream.seek(0, SEEK_END)
            stream.seek(max(0, size - 65536))
            lines = stream.read(65536).split(b"\n")[:-1]
    except OSError:
        return None
    for line in reversed(lines):
        match = ITERATION_LINE.fullmatch(line)
        if match is not None and len(match[1]) <= 12:
            return int(match[1])
    return None


class LocalBoxRuns:
    def __init__(self, launcher: str | None):
        self.launcher = launcher
        self.lock = Lock()
        self.active: str | None = None
        self.errors: dict[str, str] = {}

    def start(self, case: Path) -> None:
        with self.lock:
            if self.active is not None:
                raise ValueError("다른 계산이 실행 중입니다. 완료 후 다시 시도하세요.")
            verify_workspace_box(case)
            self.active = case.name
            self.errors.pop(case.name, None)
            thread = Thread(target=self.solve, args=(case,), name="windforma-openfoam", daemon=False)
            try:
                thread.start()
            except RuntimeError:
                self.active = None
                raise

    def solve(self, case: Path) -> None:
        try:
            solve_prepared_box(case, self.launcher)
        except CalledProcessError as error:
            with self.lock:
                self.errors[case.name] = f"OpenFOAM이 종료 코드 {error.returncode}를 반환했습니다. 케이스 로그를 확인하세요."
        except (OSError, ValueError, OverflowError, ParseError) as error:
            with self.lock:
                self.errors[case.name] = f"케이스를 해석할 수 없습니다. {error}"
        finally:
            with self.lock:
                self.active = None

    def progress(self, case: Path, status: str) -> dict:
        with self.lock:
            active, error = self.active, self.errors.get(case.name)
        if active != case.name:
            if error is not None:
                return {"state": "failed", "message": error}
            return {"state": "finished" if status in ("passed", "review") else "idle"}
        target = Job.read_case(case).solver.iterations
        iteration = latest_solver_iteration(case / "log.simpleFoam")
        return {"state": "running", "iteration": iteration, "target": target}

    def controls(self, case: Path, token: str, case_url: str, status: str) -> str:
        with self.lock:
            active, error = self.active, self.errors.get(case.name)
        if active == case.name:
            progress_url = "/solve-status" + case_url.removeprefix("/case")
            return f'''
            <div class="run-feedback" data-progress-url="{progress_url}">
              <div><span role="status" data-run-message>OpenFOAM 계산 실행 중</span>
                <a href="{case_url}">상태 새로고침</a></div>
              <progress aria-label="OpenFOAM 반복 진행률" max="1" hidden></progress>
              <span class="iteration-count" data-run-count></span>
            </div>
            <script src="/workspace.js" defer></script>'''
        if error:
            return f'<p class="form-error" role="alert">{escape(error)}</p>'
        if status != "prepared" or not (case / BOX_SNAPSHOT).is_file() or (case / BOX_SOLVE_MARKER).exists():
            return ""
        if active is not None:
            return '<p class="run-feedback" role="status">다른 케이스의 계산이 끝나면 이 케이스를 실행할 수 있습니다.</p>'
        return f'''
        <form action="/solve" method="post" class="run-actions">
          <input type="hidden" name="token" value="{escape(token)}">
          <input type="hidden" name="name" value="{escape(case.name)}">
          <button class="primary" type="submit">OpenFOAM 실행</button>
        </form>'''
