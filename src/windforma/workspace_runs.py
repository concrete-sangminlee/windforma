"""Dispatch one local OpenFOAM operation at a time."""

from html import escape
from importlib.resources import files
import json
from os import SEEK_END
from pathlib import Path
import re
from subprocess import CalledProcessError
from threading import Lock, Thread
from xml.etree.ElementTree import ParseError

from .box_solver import BOX_SOLVE_MARKER, solve_prepared_box
from .config import Job
from .provenance import CASE_FILES
from .stl_context import CONTEXT_FILES, SCENE_SURFACE
from .stl_mesh import run_stl_mesh
from .stl_mesh_report import stl_mesh_report
from .stl_native import surface_check_diagnostic
from .stl_provenance import CHECKED_MESH_FILES, MESH_SNAPSHOT, record_snapshot, verify_checked_mesh, verify_snapshot
from .stl_solver import STL_SOLVE_MARKER, solve_stl
from .workspace_study_runner import STUDY_SOURCE, run_workspace_study, verify_study_preparation


BOX_SNAPSHOT = ".windforma-workspace-box.json"
BOX_FILES = (*CASE_FILES, "run-openfoam.sh")
STL_PREPARATION = ".windforma-workspace-stl.json"
STL_PREPARATION_FILES = (
    "inputs.json", "geometry-source.stl", "geometry-import.json", "stl-mesh.json", "mesh-stl.sh",
    "system/blockMeshDict", "system/controlDict", "system/snappyHexMeshDict", "system/fvSchemes", "system/fvSolution",
    "constant/triSurface/building.stl",
)
STL_MESH_ATTEMPT = ".windforma-workspace-mesh-attempted"
STL_MESH_REPORT = "mesh-report.json"
MESH_STAGES = (("surfaceCheck", "STL 표면 확인"), ("blockMesh", "배경 격자 생성"),
               ("snappyHexMesh", "건물 표면 격자 생성"), ("checkMesh", "완성 격자 검사"))
ITERATION_LINE = re.compile(rb"Time\s*=\s*(\d+)\s*")


def record_workspace_box(case: Path) -> None:
    record_snapshot(case, BOX_SNAPSHOT, BOX_FILES)


def record_workspace_stl(case: Path) -> None:
    record_snapshot(case, STL_PREPARATION, workspace_stl_inputs(case))


def workspace_stl_inputs(case: Path) -> tuple[str, ...]:
    if (case / "context-source.stl").is_file():
        return (*STL_PREPARATION_FILES, "context-source.stl", "target-transform.json", *CONTEXT_FILES)
    return STL_PREPARATION_FILES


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


def verify_workspace_stl_inputs(case: Path, *, meshed: bool) -> None:
    inputs = workspace_stl_inputs(case)
    for folder in ("system", "constant", "constant/triSurface"):
        path = case / folder
        expected = {filename.removeprefix(f"{folder}/").split("/", 1)[0]
                    for filename in inputs if filename.startswith(f"{folder}/")}
        if folder == "constant" and meshed:
            expected.add("polyMesh")
        if path.is_symlink() or not path.is_dir():
            raise ValueError("준비한 STL 격자 입력 폴더를 확인할 수 없습니다.")
        actual = {item.name for item in path.iterdir()
                  if not (meshed and folder == "constant/triSurface"
                          and surface_check_diagnostic(item, scene=SCENE_SURFACE in inputs))}
        if actual != expected:
            raise ValueError("준비한 STL 격자 입력이 변경됐습니다. 원본을 복구하거나 새 케이스를 만드세요.")
    for filename in (*inputs, STL_PREPARATION):
        path = case / filename
        if not path.is_file() or path.is_symlink():
            raise ValueError("작업 공간에서 준비한 STL 케이스만 격자화할 수 있습니다.")
    template = files("windforma").joinpath("templates", "mesh-stl.sh")
    if (case / "mesh-stl.sh").read_bytes() != template.read_bytes():
        raise ValueError("Windforma에서 생성한 격자 실행 파일을 사용하세요.")
    if verify_snapshot(case, STL_PREPARATION, inputs, "preparation", "STL inputs")["status"] != "verified":
        raise ValueError("격자 입력 파일의 체크섬을 확인할 수 없습니다.")


def verify_workspace_stl_mesh(case: Path) -> None:
    marker = case / STL_MESH_ATTEMPT
    if marker.exists() or marker.is_symlink() or next(case.glob("log.*"), None) is not None:
        raise ValueError("이 케이스에서 격자 생성을 이미 시도했습니다. 기존 파일을 보존하고 새 케이스를 준비하세요.")
    verify_workspace_stl_inputs(case, meshed=False)


def verify_workspace_stl_solve(case: Path) -> None:
    for filename in (STL_SOLVE_MARKER, "0", "run-openfoam.sh", "log.simpleFoam", "postProcessing", "VTK"):
        path = case / filename
        if path.exists() or path.is_symlink():
            raise ValueError("이미 계산을 시도한 STL 케이스입니다. 새 케이스를 준비하세요.")
    verify_workspace_stl_inputs(case, meshed=True)
    for filename in (*CHECKED_MESH_FILES, MESH_SNAPSHOT):
        path = case / filename
        if not path.is_file() or path.is_symlink() or path.parent.is_symlink():
            raise ValueError("검사를 완료한 OpenFOAM 격자가 필요합니다.")
    if verify_checked_mesh(case)["status"] != "verified":
        raise ValueError("OpenFOAM으로 검사한 격자 파일의 체크섬을 확인할 수 없습니다.")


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


class LocalRuns:
    def __init__(self, launcher: str | None):
        self.launcher = launcher
        self.lock = Lock()
        self.active: tuple[str, str] | None = None
        self.errors: dict[str, str] = {}

    def start(self, case: Path, operation: str) -> None:
        with self.lock:
            if self.active is not None:
                raise ValueError("다른 계산이 실행 중입니다. 완료 후 다시 시도하세요.")
            if operation == "mesh":
                verify_workspace_stl_mesh(case)
            elif operation == "solve-stl":
                verify_workspace_stl_solve(case)
            elif operation in ("study-stl", "study-box"):
                verify_study_preparation(case, imported=operation == "study-stl")
            else:
                verify_workspace_box(case)
            self.active = case.name, operation
            self.errors.pop(case.name, None)
            thread = Thread(target=self.run, args=(case, operation), name="windforma-openfoam", daemon=False)
            try:
                thread.start()
            except RuntimeError:
                self.active = None
                raise

    def run(self, case: Path, operation: str) -> None:
        try:
            if operation == "mesh":
                (case / STL_MESH_ATTEMPT).touch(exist_ok=False)
                run_stl_mesh(case, self.launcher)
                with (case / STL_MESH_REPORT).open("x", encoding="utf-8") as output:
                    json.dump(stl_mesh_report(case), output, indent=2, allow_nan=False)
                    output.write("\n")
            elif operation == "solve-stl":
                solve_stl(case, self.launcher)
            elif operation in ("study-stl", "study-box"):
                run_workspace_study(case, self.launcher, imported=operation == "study-stl")
            else:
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
            active, operation = self.active or (None, None)
            error = self.errors.get(case.name)
        if active != case.name:
            if error is not None:
                return {"state": "failed", "message": error}
            if status == "meshed":
                return {"state": "finished", "message": "격자 생성 및 검사가 완료됐습니다."}
            return {"state": "finished" if status in ("passed", "review") else "idle"}
        if operation == "mesh":
            message = next((label for name, label in reversed(MESH_STAGES) if (case / f"log.{name}").is_file()),
                           "OpenFOAM 격자 생성 준비 중")
            return {"state": "running", "iteration": None, "message": message}
        target = Job.read_case(case).solver.iterations
        iteration = latest_solver_iteration(case / "log.simpleFoam")
        return {"state": "running", "iteration": iteration, "target": target}

    def study_status(self, name: str, reported: int, total: int) -> dict:
        with self.lock:
            active, _ = self.active or (None, None)
            error = self.errors.get(name)
        if active == name:
            return {"state": "running", "iteration": reported, "target": total, "unit": "개",
                    "message": "OpenFOAM 풍향 연구 실행 중"}
        if error is not None:
            return {"state": "failed", "message": error}
        if reported == total:
            return {"state": "finished", "message": "모든 풍향의 결과가 준비됐습니다."}
        return {"state": "idle"}

    def study_controls(self, directory: Path, token: str, reported: int, total: int, url: str) -> str:
        name = directory.name
        status = self.study_status(name, reported, total)
        if status["state"] == "running":
            progress = url.replace("/study?", "/study-progress?", 1)
            return f'''
            <div class="run-feedback" data-progress-url="{escape(progress)}">
              <div><span role="status" data-run-message>OpenFOAM 풍향 연구 실행 중</span>
                <a href="{escape(url)}">상태 새로고침</a></div>
              <progress aria-label="풍향 연구 진행률" max="{total}" value="{reported}"></progress>
              <span class="iteration-count" data-run-count></span>
            </div>
            <script src="/workspace.js" defer></script>'''
        if status["state"] == "failed":
            return f'<p class="form-error" role="alert">{escape(status["message"])}</p>'
        if status["state"] == "finished" or not (directory / STUDY_SOURCE).is_file():
            return ""
        with self.lock:
            if self.active is not None:
                return '<p class="run-feedback" role="status">다른 계산이 끝나면 풍향 연구를 시작할 수 있습니다.</p>'
        return f'''
        <form action="/run-study" method="post" class="run-actions">
          <input type="hidden" name="token" value="{escape(token)}">
          <input type="hidden" name="name" value="{escape(name)}">
          <button class="primary" type="submit">전체 풍향 해석 실행</button>
        </form>'''

    def controls(self, case: Path, token: str, case_url: str, status: str) -> str:
        with self.lock:
            active, operation = self.active or (None, None)
            error = self.errors.get(case.name)
        if active == case.name:
            progress_url = "/solve-status" + case_url.removeprefix("/case")
            title = "OpenFOAM 격자 생성 중" if operation == "mesh" else "OpenFOAM 계산 실행 중"
            return f'''
            <div class="run-feedback" data-progress-url="{progress_url}">
              <div><span role="status" data-run-message>{title}</span>
                <a href="{case_url}">상태 새로고침</a></div>
              <progress aria-label="OpenFOAM 반복 진행률" max="1" hidden></progress>
              <span class="iteration-count" data-run-count></span>
            </div>
            <script src="/workspace.js" defer></script>'''
        if error:
            return f'<p class="form-error" role="alert">{escape(error)}</p>'
        imported = (case / STL_PREPARATION).is_file()
        if status == "meshed" and imported and not (case / STL_SOLVE_MARKER).exists():
            action, label = "/solve-stl", "OpenFOAM 실행"
        elif status == "prepared" and imported and not (case / STL_MESH_ATTEMPT).exists():
            action, label = "/mesh", "OpenFOAM 격자 생성"
        elif status == "prepared" and (case / BOX_SNAPSHOT).is_file() and not (case / BOX_SOLVE_MARKER).exists():
            action, label = "/solve", "OpenFOAM 실행"
        else:
            return ""
        if active is not None:
            return '<p class="run-feedback" role="status">다른 케이스의 계산이 끝나면 이 케이스를 실행할 수 있습니다.</p>'
        return f'''
        <form action="{action}" method="post" class="run-actions">
          <input type="hidden" name="token" value="{escape(token)}">
          <input type="hidden" name="name" value="{escape(case.name)}">
          <button class="primary" type="submit">{label}</button>
        </form>'''
