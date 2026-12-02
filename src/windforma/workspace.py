"""Local, read-only browser for Windforma case folders."""

from dataclasses import dataclass
from functools import partial
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
from pathlib import Path


ASSETS = files("windforma").joinpath("workspace_assets")
REPORTS = (
    ("stl-summary.json", "STL 건물"),
    ("abl-summary.json", "빈 대기경계층"),
    ("summary.json", "직육면체"),
)
REPORT_LIMIT = 1024 * 1024


@dataclass(frozen=True)
class CaseEntry:
    name: str
    geometry: str
    status: str


def is_case_file(path: Path) -> bool:
    return not path.is_symlink() and path.is_file()


def read_case_status(path: Path) -> str:
    try:
        with path.open("rb") as stream:
            raw = stream.read(REPORT_LIMIT + 1)
        if len(raw) > REPORT_LIMIT:
            return "unavailable"
        report = json.loads(raw)
        if not isinstance(report, dict) or report.get("schema_version") != 1:
            return "unavailable"
        quality = report.get("quality")
        screening = report.get("screening_status")
        if screening is None and isinstance(quality, dict):
            screening = quality.get("status")
        if screening == "screening_checks_passed":
            return "passed"
        if isinstance(screening, str) and screening:
            return "review"
    except (OSError, ValueError, RecursionError):
        pass
    return "unavailable"


def scan_cases(root: Path) -> list[CaseEntry]:
    entries = []
    for folder in sorted(root.iterdir(), key=lambda path: (path.name.casefold(), path.name)):
        if folder.name.startswith(".") or folder.is_symlink() or not folder.is_dir():
            continue
        if not is_case_file(folder / "inputs.json"):
            continue
        for report, geometry in REPORTS:
            if is_case_file(folder / report):
                entries.append(CaseEntry(folder.name, geometry, read_case_status(folder / report)))
                break
        else:
            if is_case_file(folder / "stl-checked-mesh.json"):
                entries.append(CaseEntry(folder.name, "STL 건물", "meshed"))
            elif is_case_file(folder / "stl-mesh.json"):
                entries.append(CaseEntry(folder.name, "STL 건물", "prepared"))
            else:
                entries.append(CaseEntry(folder.name, "유형 미확인", "prepared"))
    return entries


def render_workspace(root: Path) -> str:
    labels = {
        "passed": "수치 검사 통과", "review": "수치 검사 검토", "unavailable": "보고서 확인 필요",
        "meshed": "격자 검사 완료", "prepared": "입력 준비",
    }
    entries = scan_cases(root)
    if entries:
        rows = "".join(
            f'<tr><th scope="row">{escape(entry.name)}</th><td>{entry.geometry}</td>'
            f'<td><span class="status {entry.status}">{labels[entry.status]}</span></td></tr>'
            for entry in entries
        )
        cases = (
            '<table><caption class="visually-hidden">해석 케이스</caption><thead><tr>'
            '<th scope="col">케이스</th><th scope="col">해석 유형</th><th scope="col">상태</th>'
            f'</tr></thead><tbody>{rows}</tbody></table>'
        )
    else:
        cases = '<p class="empty">이 폴더에 해석 케이스가 없습니다. 기존 케이스의 상위 폴더를 지정해 실행하세요.</p>'
    return f'''<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>해석 케이스 · Windforma</title>
  <link rel="stylesheet" href="/workspace.css">
</head>
<body>
  <header class="masthead"><div class="frame brand"><span aria-hidden="true"></span>Windforma</div></header>
  <main class="frame">
    <div class="intro"><div><h1>해석 케이스</h1><p class="path">{escape(str(root))}</p></div>
      <p class="count">{len(entries):,}개 케이스</p></div>
    <section class="panel" aria-label="케이스 목록">{cases}</section>
    <p class="scope">수치 검사는 계산 결과의 상태를 나타냅니다. 설계에 적용하려면 별도의 물리 검증이 필요합니다.</p>
  </main>
</body>
</html>'''


class WorkspaceHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, root: Path, **kwargs):
        self.root = root
        super().__init__(*args, **kwargs)

    def do_GET(self) -> None:
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            self.send_error(400, "Use the local Windforma URL")
            return
        if self.path == "/":
            try:
                content = render_workspace(self.root).encode("utf-8")
            except OSError:
                self.send_error(503, "The selected case directory is unavailable")
                return
            content_type = "text/html; charset=utf-8"
        elif self.path == "/workspace.css":
            content = ASSETS.joinpath("workspace.css").read_bytes()
            content_type = "text/css; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)


def serve_workspace(root: Path, port: int) -> None:
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("workspace root must be a directory")
    if not 0 <= port <= 65535:
        raise ValueError("workspace port must be between 0 and 65535")
    with ThreadingHTTPServer(("127.0.0.1", port), partial(WorkspaceHandler, root=root)) as server:
        print(f"Windforma workspace: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return
