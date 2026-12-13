"""Write the configuration files for an OpenCFD OpenFOAM case."""

from dataclasses import asdict
from importlib.resources import files
import json
from pathlib import Path
from string import Template

from .abl_profile import KEPSILON_C1, KEPSILON_C2, equilibrium_sigma_epsilon, inlet_omega, inlet_sample
from .config import Job, RANS_C_MU, TransientPlan, VON_KARMAN, Wind
from .dfsem import DfsemInlet, PROFILE_FILE, dfsem_boundary_data
from .mesh import FACADES, block_mesh, foam_vector
from .surface_preview import preview_function


DIMENSIONS = {
    "U": "[0 1 -1 0 0 0 0]",
    "p": "[0 2 -2 0 0 0 0]",
    "k": "[0 2 -2 0 0 0 0]",
    "epsilon": "[0 2 -3 0 0 0 0]",
    "omega": "[0 0 -1 0 0 0 0]",
    "nut": "[0 2 -1 0 0 0 0]",
}


def write_foam(path: Path, body: str, kind: str = "dictionary") -> None:
    path.write_text(
        f"FoamFile\n{{\n    version 2.0;\n    format ascii;\n    class {kind};\n"
        f"    object {path.name};\n}}\n\n{body.strip()}\n",
        encoding="ascii",
    )


def fixed_height_profile(rows, initial: str) -> str:
    table = " ".join(f"({height} {value})" for height, value in rows)
    return ("type fixedProfile; direction (0 0 1); origin 0; "
            "profile { type table; outOfBounds clamp; interpolationScheme linear; "
            f"values ({table}); }} value uniform {initial};")


def field_conditions(wind: Wind, dissipation_field: str = "epsilon", *, mapped_ground: bool = False) -> dict[str, tuple[str, str, str, str, str]]:
    direction = (*wind.direction, 0.0)
    velocity = foam_vector([wind.reference_speed_m_s * value for value in direction])
    reference = inlet_sample(wind, wind.reference_height_m)
    k = reference["k_m2_s2"]
    if dissipation_field == "omega":
        decay = inlet_omega(wind, wind.reference_height_m)
        decay_inlet, decay_wall = "atmBoundaryLayerInletOmega", "omegaWallFunction"
    else:
        decay = reference["epsilon_m2_s3"]
        decay_inlet, decay_wall = "atmBoundaryLayerInletEpsilon", "epsilonWallFunction"
    abl = (
        f"flowDir {foam_vector(direction)}; zDir (0 0 1); kappa {VON_KARMAN}; Cmu {RANS_C_MU};"
        f" Uref {wind.reference_speed_m_s}; Zref {wind.reference_height_m};"
        f" z0 uniform {wind.roughness_length_m}; d uniform 0;"
    )
    velocity_inlet = f"type atmBoundaryLayerInletVelocity; {abl} value uniform {velocity};"
    if wind.inlet_velocity_profile is not None:
        scale = wind.velocity_profile_scale
        rows = ((height, foam_vector([scale * speed * component for component in direction]))
                for height, speed in wind.inlet_velocity_profile)
        velocity_inlet = fixed_height_profile(rows, velocity)
    energy_inlet = f"type atmBoundaryLayerInletK; {abl} value uniform {k};"
    if wind.inlet_tke_profile is not None:
        energy_inlet = fixed_height_profile(wind.inlet_tke_profile, str(k))
    ground_z0 = ('\n#include "../constant/windforma/groundZ0"\n' if mapped_ground
                 else f"z0 uniform {wind.effective_ground_roughness_length_m}; ")
    return {
        "U": (
            velocity,
            velocity_inlet,
            f"type pressureInletOutletVelocity; value uniform {velocity};",
            "type noSlip;",
            "type noSlip;",
        ),
        "p": ("0", "type zeroGradient;", "type fixedValue; value uniform 0;",
              "type zeroGradient;", "type zeroGradient;"),
        "k": (
            str(k),
            energy_inlet,
            f"type inletOutlet; inletValue uniform {k}; value uniform {k};",
            f"type kqRWallFunction; value uniform {k};",
            f"type kqRWallFunction; value uniform {k};",
        ),
        dissipation_field: (
            str(decay),
            f"type {decay_inlet}; {abl} value uniform {decay};",
            f"type inletOutlet; inletValue uniform {decay}; value uniform {decay};",
            f"type {decay_wall}; value uniform {decay};",
            f"type {decay_wall}; value uniform {decay};",
        ),
        "nut": (
            "0",
            "type calculated; value uniform 0;",
            "type calculated; value uniform 0;",
            "type nutkWallFunction; value uniform 0;",
            f"type atmNutkWallFunction; kappa {VON_KARMAN}; Cmu {RANS_C_MU}; {ground_z0}value uniform 0;",
        ),
    }


def control_dict(job: Job, *, obstacle: bool = True, load_patches: tuple[str, ...] = FACADES,
                 context_loads: bool = False, transient: TransientPlan | None = None) -> str:
    groups = {"buildingLoads": load_patches} if obstacle else {}
    if context_loads:
        groups["contextLoads"] = ("context",)
    sampled = tuple(patch for patches in groups.values() for patch in patches)
    preview = preview_function(sampled, job.solver.iterations) if sampled and transient is None else ""
    loads = "".join(f"""
    {name}
    {{
        type forces;
        libs (forces);
        patches ({' '.join(patches)});
        rho rhoInf;
        rhoInf {job.wind.air_density_kg_m3};
        CofR (0 0 0);
        writeControl timeStep;
        writeInterval 1;
    }}
""" for name, patches in groups.items())
    boundary_flux = "".join(f"""
    {patch}Phi
    {{
        type surfaceFieldValue;
        libs (fieldFunctionObjects);
        regionType patch;
        name {patch};
        operation sum;
        fields (phi);
        writeFields false;
        writePrecision 16;
        executeControl writeTime;
        writeControl writeTime;
    }}
""" for patch in ("inlet", "outlet"))
    application, end, step, write_interval, clock = "simpleFoam", job.solver.iterations, 1, job.solver.iterations, ""
    if transient is not None:
        application = "pimpleFoam"
        end, step, write_interval = format(transient.duration_s, ".15g"), transient.time_step_s, transient.steps
        clock = "timePrecision 12;\nadjustTimeStep false;\n"
    return f"""
application {application};
startFrom startTime;
startTime 0;
stopAt endTime;
endTime {end};
deltaT {step};
writeControl timeStep;
writeInterval {write_interval};
purgeWrite 0;
writeFormat binary;
writePrecision 10;
{clock}writeCompression off;
runTimeModifiable false;

functions
{{
{loads}{boundary_flux}{preview}    wallYPlus
    {{
        type yPlus;
        libs (fieldFunctionObjects);
        executeControl writeTime;
        writeControl writeTime;
    }}
}}
"""



def write_model_files(job: Job, directory: Path, *, les: bool = False) -> None:
    write_foam(directory / "constant/transportProperties",
               f"transportModel Newtonian;\nnu {job.solver.kinematic_viscosity_m2_s};")
    if les:
        write_foam(directory / "constant/turbulenceProperties",
                   "simulationType LES;\nLES { LESModel Smagorinsky; delta cubeRootVol; turbulence on; printCoeffs on; }")
        return
    diffusion = ""
    if job.solver.equilibrium_abl_diffusion:
        diffusion = (
            f"kEpsilonCoeffs {{ Cmu {RANS_C_MU}; C1 {KEPSILON_C1}; "
            f"C2 {KEPSILON_C2}; sigmaEps {equilibrium_sigma_epsilon():.12g}; }}"
        )
    write_foam(
        directory / "constant/turbulenceProperties",
        f"simulationType RAS;\nRAS {{ RASModel {job.solver.turbulence_model}; turbulence on; printCoeffs on; {diffusion} }}",
    )


def write_fv_solution(job: Job, directory: Path, *, imported: bool = False, transient: bool = False,
                      les: bool = False) -> None:
    source = files("windforma").joinpath("templates", "fvSolution").read_text(encoding="ascii")
    field_pattern = f"(U|k|{job.solver.dissipation_field})"
    if transient:
        field_pattern += "(Final)?"
    rendered = Template(source).substitute(
        **job.solver.simple_controls(imported=imported),
        algorithm="PIMPLE" if transient else "SIMPLE",
        final_pressure="    pFinal { $p; relTol 0; }\n" if transient else "",
        field_pattern="U(Final)?" if les else field_pattern,
        dissipation_field=job.solver.dissipation_field,
        time_correctors="    nOuterCorrectors 2;\n    nCorrectors 2;\n" if transient else "",
    )
    write_foam(directory / "system" / "fvSolution", rendered)


def initial_fields(wind: Wind, directory: Path, patches: dict[str, str],
                   wall_names: tuple[str, ...] = FACADES, *, dfsem: DfsemInlet | None = None,
                   dissipation_field: str = "epsilon", mapped_ground: bool = False) -> None:
    (directory / "0").mkdir()
    for name, (initial, inlet, outlet, wall, ground) in field_conditions(wind, dissipation_field, mapped_ground=mapped_ground).items():
        if dfsem is not None:
            if name in ("k", "epsilon"):
                continue
            if name == "U":
                inlet = dfsem.boundary_condition()
            if name == "nut":
                wall = "type nutUSpaldingWallFunction; value uniform 0;"
        conditions = {"inlet": inlet, "outlet": outlet, "ground": ground,
                      **dict.fromkeys(wall_names, wall)}
        boundary = "\n".join(
            f"    {patch} {{ {conditions.get(patch, f'type {patch_type};')} }}"
            for patch, patch_type in patches.items()
        )
        write_foam(
            directory / "0" / name,
            f"dimensions {DIMENSIONS[name]};\ninternalField uniform {initial};\n"
            f"boundaryField\n{{\n{boundary}\n}}",
            "volVectorField" if name == "U" else "volScalarField",
        )


def write_fv_schemes(job: Job, directory: Path, *, transient: bool = False, les: bool = False) -> None:
    schemes = files("windforma").joinpath("templates", "fvSchemes").read_text(encoding="ascii")
    schemes = schemes.replace("div(phi,epsilon)", f"div(phi,{job.solver.dissipation_field})")
    if job.solver.turbulence_advection == "upwind":
        schemes = schemes.replace("bounded Gauss limitedLinear 1", "bounded Gauss upwind")
    if transient:
        scheme = "backward" if les else "Euler"
        schemes = schemes.replace("default steadyState;", f"default {scheme};", 1)
    if les:
        schemes = schemes.replace("bounded Gauss linearUpwind grad(U)", "Gauss LUST grad(U)")
    write_foam(directory / "system" / "fvSchemes", schemes)


def write_numerics(job: Job, directory: Path, *, imported: bool = False, transient: bool = False,
                   les: bool = False) -> None:
    templates = files("windforma").joinpath("templates")
    if not imported or transient:
        write_fv_schemes(job, directory, transient=transient, les=les)
    write_fv_solution(job, directory, imported=imported, transient=transient, les=les)
    script = templates.joinpath("run-openfoam.sh").read_text(encoding="ascii")
    if transient:
        script = script.replace("simpleFoam", "pimpleFoam")
    if les:
        script = script.replace("'(U k epsilon)'", "'(U)'")
    elif job.solver.dissipation_field == "omega":
        script = script.replace("'(U k epsilon)'", "'(U k omega)'")
    (directory / "run-openfoam.sh").write_text(script, encoding="ascii")


def prepare_case(job: Job, directory: Path, *, obstacle: bool = True, transient: TransientPlan | None = None,
                 dfsem: DfsemInlet | None = None, mapped_ground: bool = False) -> int:
    if mapped_ground and (obstacle or transient is not None):
        raise ValueError("Mapped ground roughness requires a steady empty-domain case.")
    if job.solver.turbulence_model == "kOmegaSST" or job.solver.turbulence_advection != "limitedLinear":
        raise ValueError("kOmegaSST and upwind turbulence transport are supported for steady imported STL cases")
    if dfsem is not None and (transient is None or not obstacle):
        raise ValueError("DFSEM is supported for rectangular transient building cases")
    boundary_data = dfsem_boundary_data(job, dfsem) if dfsem is not None else ()
    mesh, patches, cell_count = block_mesh(job, obstacle=obstacle)
    if job.solver.ranks > cell_count:
        raise ValueError(f"solver.ranks exceeds the number of mesh cells ({cell_count})")
    directory.mkdir(parents=True, exist_ok=False)
    for child in ("constant", "system"):
        (directory / child).mkdir()

    write_foam(directory / "system/blockMeshDict", mesh)
    write_foam(directory / "system/controlDict", control_dict(job, obstacle=obstacle, transient=transient))
    write_numerics(job, directory, transient=transient is not None, les=dfsem is not None)
    write_foam(directory / "system/decomposeParDict",
               f"numberOfSubdomains {job.solver.ranks};\nmethod scotch;")
    write_model_files(job, directory, les=dfsem is not None)
    if mapped_ground:
        (directory / "constant/windforma").mkdir()
        (directory / "constant/windforma/groundZ0").write_text(f"z0 uniform {job.wind.effective_ground_roughness_length_m};\n", encoding="ascii")
    initial_fields(job.wind, directory, patches, dfsem=dfsem, mapped_ground=mapped_ground)
    if dfsem is not None:
        (directory / PROFILE_FILE).write_bytes(dfsem.raw)
        for name, kind, values in boundary_data:
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            write_foam(path, f"{len(values)}\n(\n" + "\n".join(values) + "\n)", kind)
    (directory / "inputs.json").write_text(json.dumps(asdict(job), indent=2) + "\n", encoding="utf-8")
    if not obstacle:
        (directory / ".windforma-empty-abl").touch()
    return cell_count
