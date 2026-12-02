# Windforma

Python CLI로 건물 주변 바람을 해석합니다. 첫 버전은 평탄한 지면 위에 놓인 단일 직육면체를 대상으로 합니다. 길이·풍향·풍속을 입력하면 OpenFOAM 격자와 경계조건을 생성하고, 정상 RANS 해석에서 외벽 평균 압력계수와 전체 풍력·기초 모멘트를 추출합니다.

## 설치 및 실행

Python 3.11 이상과 OpenCFD OpenFOAM v2512 환경을 사용합니다.

```bash
python -m pip install -e .
windforma prepare examples/box.toml --case runs/box-inputs
windforma run examples/box.toml --case runs/box-results
```

`prepare`는 계산 전 격자 사전과 경계조건을 살펴볼 때 사용합니다. `run`에는 새 케이스 경로를 지정합니다. Docker를 사용하면 저장소에 포함된 런처가 지정된 OpenFOAM v2512 이미지를 실행합니다. Linux amd64 이미지이며, 해당 플랫폼을 실행할 수 있는 Docker를 사용합니다.

브라우저 또는 `prepare`에서 생성한 직육면체 케이스는 `windforma run-prepared runs/box-inputs`로 해석할 수 있습니다. 이 명령은 계산을 시도한 케이스의 파일을 보호합니다.

```bash
windforma run examples/box.toml --case runs/box-results \
  --foam-launcher ./scripts/openfoam-docker --require-converged
```

`WINDFORMA_FOAM_LAUNCHER` 환경변수로도 런처를 설정할 수 있습니다. 직접 작성한 런처는 `CASE_DIRECTORY COMMAND [ARG ...]`를 인수로 받아 케이스 디렉터리에서 명령을 실행해야 합니다. 병렬 해석에서는 OpenFOAM 실행 환경의 MPI를 사용합니다. 이미 해석한 케이스의 압력·수렴 CSV와 요약 JSON은 `windforma report runs/box-results`로 다시 생성할 수 있습니다.

같은 건물과 풍향·풍속을 사용한 두 케이스의 하중과 면별 평균 압력계수 변화를 비교할 수 있습니다.

```bash
windforma compare runs/box-reference runs/box-refined
```

세 격자의 이산화 민감도를 확인하려면 [격자 연구 절차](docs/validation.md#three-grid-diagnostics)를 참고하세요.

## 입력과 결과

`windforma workspace --root runs`를 실행하고 표시된 로컬 주소를 열면 케이스 목록이 나타납니다. 화면에서 직육면체의 치수와 풍향·풍속을 입력해 OpenFOAM 케이스를 준비하거나, 기존 케이스의 하중·수치 검사 결과와 원본 파일을 확인할 수 있습니다.

OpenFOAM 런처를 사용하는 경우 `windforma workspace --root runs --foam-launcher ./scripts/openfoam-docker`로 시작합니다. 작업 공간에서 만든 직육면체 케이스의 상세 화면에서 **OpenFOAM 실행**을 선택하고, 완료 후 **상태 새로고침**으로 결과를 확인합니다.

**STL 가져오기**에서 원본 파일의 단위와 풍향을 고르면 외곽 범위를 기준으로 건물 중앙과 지면을 맞춥니다. 상세 화면의 **OpenFOAM 격자 생성**에서 표면 교차 검사와 격자 검사를 실행합니다. 검사가 끝난 케이스는 **OpenFOAM 실행**을 선택해 해석하고, 같은 화면에서 하중과 외벽 압력을 확인할 수 있습니다.

STL 결과의 **층별 구조 하중**에서 층 구간과 절점 좌표 CSV를 입력합니다. 절점별 힘과 모멘트를 확인한 뒤 구조 모델용 CSV와 계산 출처·평형 검사에 대한 JSON을 내려받을 수 있습니다.

[예제 설정](examples/box.toml)의 폭은 동–서 방향, 깊이는 남–북 방향입니다. 풍향은 북쪽에서 시계방향으로 증가하며 바람이 불어오는 방향을 뜻합니다. 예를 들어 270°는 서풍입니다. 풍속은 지정한 기준 높이에서의 평균 풍속입니다. 유입 경계는 중립 로그 풍속 프로파일을 사용합니다. 거칠기 길이와 공기 밀도를 입력할 수 있습니다. `[solver]`의 `ground_first_cell_m`과 `roof_first_cell_m`으로 지면·지붕 위 첫 셀 높이를 각각 지정할 수 있습니다. `facade_first_cell_m`은 네 수직 외벽에 접한 첫 수평 셀의 폭을 지정합니다.

| 파일 | 내용 |
| --- | --- |
| `summary.json` | 격자 수·품질 지표, 표면별 y+, 기준 동압, 풍향·횡풍 방향 힘, 전도·비틀림 모멘트, 면별 압력계수와 압력에 의한 힘·모멘트, 수치 검사, OpenFOAM 빌드와 케이스 파일 체크섬 |
| `facade_pressure.csv` | 각 격자 면의 중심 좌표, 면적, 게이지 압력(Pa), 압력계수 |
| `convergence.csv` | 반복별 초기 잔차와 연속 방정식 오차, 같은 반복의 전체 힘·모멘트 |
| `postProcessing/buildingLoads/0/` | OpenFOAM의 반복별 힘·모멘트 기록 |
| `VTK/`, `log.*` | 건물 표면 VTK와 계산 단계별 로그 |

게이지 압력의 기준은 원방 출구의 0 Pa입니다. 압력계수는 게이지 압력을 입력 기준 높이의 동압으로 나눈 값입니다. 힘과 모멘트의 전역 좌표축은 +X 동쪽, +Y 북쪽, +Z 위쪽입니다. 횡풍은 바람이 진행하는 방향을 바라볼 때 왼쪽이 양수이며, 모멘트 기준점은 건물 바닥 중심입니다. 힘 계수의 기준 면적은 풍향에 수직으로 투영한 건물 정면적입니다.

`quality.status`는 마지막 SIMPLE 반복의 초기 잔차와 마지막 20회 반복의 정규화 하중 변동폭을 검사합니다. `--require-converged`를 사용하면 검사 미통과 시 결과를 저장하고 종료 코드 2를 반환합니다. 별도로 표면 압력을 적분해 OpenFOAM이 계산한 압력 하중과 대조합니다. 이 검사들은 수치 선별용입니다. 풍동 데이터 대조, 격자 독립성, 접근류 유지, 최고압·돌풍 하중 및 설계기준 검토는 별도로 수행해야 합니다.

```bash
python -m unittest discover -s tests -v
```

[기여 안내](CONTRIBUTING.md) · [예제 재현과 검증 절차](docs/validation.md) · [개발 로드맵](docs/roadmap.md)
