#!/usr/bin/env bash
set -euo pipefail

run_logged() {
    local log=$1
    shift
    printf 'OpenFOAM | %s\n' "$log"
    if ! "$@" > "log.$log" 2>&1; then
        tail -n 50 "log.$log" >&2
        return 1
    fi
}

surface=constant/triSurface/building.stl
if [[ -f constant/triSurface/scene.stl ]]; then
    surface=constant/triSurface/scene.stl
fi
run_logged surfaceCheck surfaceCheck -checkSelfIntersection "$surface"
if ! grep -Fq 'Surface is not self-intersecting' log.surfaceCheck ||
   ! grep -Fq 'Surface is closed. All edges connected to two faces.' log.surfaceCheck ||
   ! grep -Fq 'Surface has no illegal triangles.' log.surfaceCheck; then
    echo 'STL failed native surfaceCheck. See log.surfaceCheck.' >&2
    exit 1
fi
run_logged blockMesh blockMesh
run_logged snappyHexMesh snappyHexMesh -overwrite
run_logged checkMesh checkMesh
if ! grep -Fxq 'Mesh OK.' log.checkMesh; then
    tail -n 35 log.checkMesh >&2
    exit 1
fi
