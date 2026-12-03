#!/usr/bin/env bash
set -euo pipefail

ranks=$1
run_logged() {
    local log=$1
    shift
    printf 'OpenFOAM | %s\n' "$log"
    if ! "$@" > "log.$log" 2>&1; then
        tail -n 50 "log.$log" >&2
        return 1
    fi
}

if [[ ! -f stl-mesh.json && ${2:-} != solve-mapped ]]; then
    run_logged blockMesh blockMesh
    run_logged checkMesh checkMesh
    if ! grep -Fxq 'Mesh OK.' log.checkMesh; then
        tail -n 35 log.checkMesh >&2
        exit 1
    fi
fi
if [[ ${2:-} == map-ground ]]; then
    run_logged groundCentres postProcess -time 0 -func writeCellCentres
    foamDictionary -precision 17 0/C -entry boundaryField.ground.value -value > ground-centres.foam
    exit 0
fi
if (( ranks > 1 )); then
    run_logged decomposePar decomposePar
    run_logged simpleFoam mpirun -np "$ranks" simpleFoam -parallel
    run_logged reconstructPar reconstructPar -latestTime
else
    run_logged simpleFoam simpleFoam
fi
if [[ -f stl-mesh.json ]]; then
    wall_patches='(building)'
    if [[ -f constant/triSurface/context.stl ]]; then
        wall_patches='(building context)'
    fi
    run_logged foamToVTK foamToVTK -latestTime -ascii -no-internal -no-point-data \
        -patches "$wall_patches" -fields '(p yPlus)'
elif [[ ! -f .windforma-empty-abl ]]; then
    run_logged foamToVTK foamToVTK -latestTime -ascii -no-internal -no-point-data \
        -patches '(east west north south roof)' -fields '(p)'
fi
run_logged foamToVTK.inlet foamToVTK -latestTime -ascii -no-internal -no-point-data \
    -patches '(inlet outlet)' -fields '(U k epsilon)' -name ABL-VTK
