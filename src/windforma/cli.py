import argparse
import csv
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import ParseError

from . import pressure_benchmark
from .abl_audit import audit_inlet
from .abl_comparison import compare_profiles
from .abl_drift import audit_profile_drift
from .abl_flux import audit_inlet_flux
from .abl_observations import benchmark_inlet, fit_inlet_roughness, read_inlet_observations
from .abl_probes import sample_empty_abl
from .abl_profile import inlet_profile
from .wind_coherence import ORIENTATIONS, analyze_coherence
from .wind_record import MAX_BYTES as WIND_RECORD_LIMIT, wind_record
from .boundary_flux import audit_open_boundary_flux
from .box_solver import solve_prepared_box
from .case import prepare_case
from .comparison import compare_cases
from .config import Job, RANS_MODELS, STL_TURBULENCE_ADVECTION, TransientPlan
from .design_spectrum import DEFAULT_PERIOD_FACTORS, DEFAULT_REQUIRED_RATIO, TARGET_KEYS
from .dfsem import DfsemInlet
from .directional import STUDY_FILE, prepare_directions, run_directions
from .directional_envelope import directional_envelope, pressure_envelope
from .empty_abl import solve_empty_abl
from .facade_benchmark import benchmark_facades
from .facade_comparison import MAX_REPORT_SIZE, assemble_facade_comparison
from .grid_study import analyze_grid_study
from .observation_stats import DATASET_KINDS
from .pressure_bands import pressure_bands
from .pressure_taps import benchmark_taps, sample_taps
from .results import summarize
from .seismic_design import CLASSES, SYSTEMS
from .site_spectrum import SHORT_PERIOD_FACTORS, SITE_KEY, STIFF_DEEP, UNCLEAR_DEPTH, ZONE_FACTORS_G
from .stl import inspect_stl
from .stl_archive import archive_stl_case, verify_stl_archive
from .stl_bands import stl_bands
from .stl_blockage import stl_blockage
from .stl_climate_qualification import qualify_stl_wind_climate
from .stl_comparison import compare_stl_solves
from .stl_coefficients import stl_coefficients
from .stl_context_flow import compare_context_flow
from .stl_context_study import compare_context_studies
from .stl_context_taps import compare_context_pressure
from .stl_copy import copy_stl_mesh
from .stl_direction_envelope import stl_direction_envelope, stl_pressure_envelope
from .stl_directional import STL_STUDY_FILE, prepare_stl_directions, run_stl_directions, stl_direction_status
from .stl_flow_benchmark import benchmark_stl_flow, benchmark_stl_flow_grid
from .stl_flow_envelope import stl_flow_envelope
from .stl_flow_probes import sample_stl_flow
from .stl_grid_study import stl_grid_study
from .stl_mesh import NearWallRefinement, WallLayers, prepare_stl_mesh, run_stl_mesh
from .stl_mesh_comparison import compare_stl_meshes
from .stl_mesh_report import stl_mesh_report
from .stl_native import check_stl_native
from .stl_qualification import qualify_stl, qualify_stl_study
from .stl_pressure import audit_stl_pressure
from .stl_pressure_grid import stl_pressure_grid
from .stl_projection import project_stl
from .stl_sections import stl_section_envelope, stl_section_loads
from .stl_solver import solve_stl, summarize_stl
from .stl_story_loads import compare_context_story_loads, export_story_load_cases, transfer_story_loads
from .stl_tap_transform import normalize_stl_taps
from .stl_tap_bands import benchmark_tap_bands
from .stl_taps import benchmark_stl_taps, sample_stl_taps
from .stl_wind_climate import evaluate_stl_wind_climate
from .stl_yplus import audit_stl_yplus
from .stl_topology import check_stl
from .stl_transform import normalize_stl, normalize_stl_context
from .tpu_mat import FAMILIES as TPU_FAMILIES, inspect_tpu_mat
from .transient import SUMMARY_FILE as TRANSIENT_SUMMARY, run_stl_transient, run_transient
from .transient_comparison import compare_time_steps
from .transient_courant import courant_report
from .transient_force_benchmark import FORCE_DIAGNOSTICS_FILE, benchmark_transient_force
from .transient_loads import export_load_series, load_window
from .wind_design import read_wind_design, wind_design_csv
from .workspace import serve_workspace


def add_stl_refinement_arguments(command):
    command.add_argument("--refinement-level", type=int, default=2)
    command.add_argument("--wake-length-h", type=float, help="downstream wake length in building heights")
    command.add_argument("--wake-level", type=int, help="refinement level in the optional wake region")
    command.add_argument("--wall-refine-distance-m", type=float)
    command.add_argument("--wall-refine-level", type=int)
    command.add_argument("--wall-layers", type=int, default=0)
    command.add_argument("--first-layer-m", type=float)
    command.add_argument("--layer-expansion", type=float)


def add_envelope_limits(command):
    command.add_argument("--require-converged", action="store_true")
    command.add_argument("--maximum-angle-gap-deg", type=float, help="limit gaps between sampled directions")


def print_envelope(result: dict, group: str, require_converged: bool) -> int:
    print(json.dumps(result, indent=2, allow_nan=False))
    passed = result["screening_pass_count"] == len(result[group])
    if result["angular_coverage"]["gap_limit_met"] is False or (require_converged and not passed):
        return 2
    return 0


def stl_mesh_options(args):
    layers = None
    if args.wall_layers:
        if args.first_layer_m is None:
            raise ValueError("--wall-layers requires --first-layer-m")
        ratio = 1.25 if args.layer_expansion is None else args.layer_expansion
        layers = WallLayers(args.wall_layers, args.first_layer_m, ratio)
    elif args.first_layer_m is not None or args.layer_expansion is not None:
        raise ValueError("layer dimensions require --wall-layers")
    near_wall = None
    if args.wall_refine_distance_m is not None:
        level = args.refinement_level if args.wall_refine_level is None else args.wall_refine_level
        near_wall = NearWallRefinement(args.wall_refine_distance_m, level)
    elif args.wall_refine_level is not None:
        raise ValueError("--wall-refine-level requires --wall-refine-distance-m")
    return args.refinement_level, args.wake_length_h, args.wake_level, layers, near_wall


def add_site_options(parser, required=False):
    parser.add_argument("--seismic-zone", choices=tuple(ZONE_FACTORS_G), required=required,
                        help="work the design spectrum out for a site in Korea: seismic zone 1 or 2 of KDS 17 10 00")
    parser.add_argument("--site-class", choices=tuple(SHORT_PERIOD_FACTORS), required=required,
                        help="site class of the ground, from s1 to s5")
    parser.add_argument("--map-acceleration", type=float,
                        help="effective ground acceleration S of the national seismic hazard map in g, in place of zone factor × 2.0")
    parser.add_argument("--stiff-deep-soil", action="store_true",
                        help="site class s4 with a mean shear wave velocity of 360 m/s or more: 80 %% of Fv")
    parser.add_argument("--bedrock-depth-unclear", action="store_true",
                        help="site class s5 with an unclear bedrock depth: 110 %% of Fa and Fv")


def site_choice(args):
    chosen = (args.seismic_zone, args.site_class)
    if chosen == (None, None):
        if args.map_acceleration is not None or args.stiff_deep_soil or args.bedrock_depth_unclear:
            raise ValueError("--map-acceleration, --stiff-deep-soil and --bedrock-depth-unclear need --seismic-zone and --site-class")
        return None
    if None in chosen:
        raise ValueError("Supply --seismic-zone together with --site-class")
    site = {"seismic_zone": args.seismic_zone, "site_class": args.site_class, STIFF_DEEP: args.stiff_deep_soil,
            UNCLEAR_DEPTH: args.bedrock_depth_unclear}
    if args.map_acceleration is not None:
        site["map_acceleration_g"] = args.map_acceleration
    return site


def site_or_values(args):
    site = site_choice(args)
    design = (args.design_sds, args.design_sd1, args.design_long_period)
    if site is not None and any(value is not None for value in design):
        raise ValueError("Give the design spectrum by --seismic-zone and --site-class or by --design-sds, --design-sd1 and "
                         "--design-long-period, not by both")
    return site, design


def design_target(args):
    scaling = dict(zip(TARGET_KEYS[3:], (*args.scaling_range, args.scaling_ratio)))
    site, design = site_or_values(args)
    if site is not None:
        return {SITE_KEY: site, **scaling}
    if any(value is not None for value in design) and None in design:
        raise ValueError("To scale to a design spectrum, supply --design-sds, --design-sd1 and --design-long-period")
    return None if design[0] is None else {**dict(zip(TARGET_KEYS, design)), **scaling}


CLASS_IMPORTANCE = {"special": ("special",), "i": ("1",), "ii": ("2", "3")}


def snow_choice(args):
    chosen = (args.ground_snow, args.snow_exposure, args.importance)
    if args.ground_snow is None:
        if chosen != (None, None, None) or args.unheated:
            raise ValueError("--snow-exposure, --unheated and --importance need --ground-snow")
        return {}
    if args.live_load is None:
        raise ValueError("--ground-snow needs --live-load")
    if args.importance is None:
        raise ValueError("The snow load needs the importance of the building: give --importance")
    grade = getattr(args, "seismic_class", None)
    if grade is not None and args.importance not in CLASS_IMPORTANCE[grade]:
        raise ValueError(f"--seismic-class {grade} belongs to importance {' or '.join(CLASS_IMPORTANCE[grade])} (KDS 41 17 00, Table 2.2-1), not to "
                         f"--importance {args.importance}")
    return {"snow": {"ground_snow_kn_m2": args.ground_snow, "exposure": args.snow_exposure or "c", "heated": not args.unheated,
                     "importance": args.importance}}


def add_snow_options(parser):
    from .snow_load import EXPOSURES, IMPORTANCES

    parser.add_argument("--ground-snow", type=float,
                        help="ground snow load of the site in kN/m² (KDS 41 12 00, Figure 4.2-1, at least 0.5); adds the snow on the flat "
                             "roof to the load combinations")
    parser.add_argument("--snow-exposure", choices=tuple(EXPOSURES),
                        help="exposure of the roof to the wind by KDS 41 12 00, Table 4.3-1, from a (windswept) to e (dense conifers); "
                             "default: c")
    parser.add_argument("--unheated", action="store_true", help="the building is not heated, so the snow load is 1.2 times as large")
    parser.add_argument("--importance", choices=tuple(IMPORTANCES), help="importance of the building by KDS 41 10 05, for the snow load")


def add_use_options(parser):
    parser.add_argument("--parking-or-assembly", action="store_true",
                        help="the floors are parking or public assembly, so the live load factor is not reduced to 0.5")
    parser.add_argument("--roof-in-use", action="store_true",
                        help="people use the roof (garden, terrace, walkway, assembly, helipad): --roof-live-load is then an ordinary live load")


def use_choice(args):
    if args.roof_in_use and not args.roof_live_load:
        raise ValueError("--roof-in-use needs --roof-live-load")
    return {"parking_or_assembly": args.parking_or_assembly, "roof_in_use": args.roof_in_use, "storage": getattr(args, "storage", False)}


def gravity_choice(args):
    snow = snow_choice(args)
    if args.live_load is None:
        if args.roof_live_load is not None or args.parking_or_assembly or args.roof_in_use or args.storage:
            raise ValueError("--roof-live-load, --roof-in-use, --storage and --parking-or-assembly need --live-load")
        if args.format == "combinations-csv":
            raise ValueError("--format combinations-csv requires --live-load")
        return None
    return {"live_load_kn_m2": args.live_load, "roof_live_load_kn_m2": args.roof_live_load or 0.0, **use_choice(args), **snow}


def wind_combination_choice(args):
    snow = snow_choice(args)
    if args.live_load is None or args.wind_load_multiplier is None:
        if (args.live_load, args.roof_live_load, args.wind_load_multiplier) != (None, None, None) or args.parking_or_assembly or args.roof_in_use:
            raise ValueError("Load combinations with wind need both --live-load and --wind-load-multiplier")
        if args.format == "combinations-csv":
            raise ValueError("--format combinations-csv requires --live-load and --wind-load-multiplier")
        return None
    return {"live_load_kn_m2": args.live_load, "roof_live_load_kn_m2": args.roof_live_load or 0.0,
            "wind_load_multiplier": args.wind_load_multiplier, **use_choice(args), **snow}


def beam_material_choice(args, seismic=False):
    from .rc_sections import STIRRUP_LIMIT_MPA

    main = (args.concrete_strength, args.rebar_yield, args.bar_centre)
    if None in main:
        if main != (None, None, None) or args.stirrup_yield is not None:
            raise ValueError("A beam design needs --concrete-strength, --rebar-yield and --bar-centre together")
        if args.format in ("beams-csv", "joints-csv", "beam-bars-csv", "beam-cutoffs-csv", "drawings-dxf"):
            raise ValueError(f"--format {args.format} requires --concrete-strength, --rebar-yield and --bar-centre")
        return None
    if seismic and None in (args.design_system, args.seismic_class, args.live_load):
        raise ValueError("A beam design needs the load combinations: give --design-system, --seismic-class and --live-load")
    if not seismic and (args.live_load is None or args.wind_load_multiplier is None):
        raise ValueError("A beam design needs the load combinations: give --live-load and --wind-load-multiplier")
    if args.stirrup_yield is None and args.rebar_yield > STIRRUP_LIMIT_MPA:
        raise ValueError(f"Give --stirrup-yield: stirrups may not be stronger than {STIRRUP_LIMIT_MPA:g} MPa (KDS 14 20 22, 4.3.1)")
    return {"concrete_strength_mpa": args.concrete_strength, "rebar_yield_mpa": args.rebar_yield,
            "stirrup_yield_mpa": args.rebar_yield if args.stirrup_yield is None else args.stirrup_yield,
            "bar_centre_mm": args.bar_centre}


def column_bar_choice(args):
    if args.column_bars is None:
        if args.format in ("columns-csv", "column-bars-csv"):
            raise ValueError(f"--format {args.format} requires --column-bars and the options of the beam design")
        return None
    if None in (args.concrete_strength, args.rebar_yield, args.bar_centre):
        raise ValueError("A column design needs the options of the beam design: give --concrete-strength, --rebar-yield and --bar-centre")
    return args.column_bars


def drawing_file(report):
    from . import rc_drawings

    if not rc_drawings.present(report):
        raise ValueError("The beams are too narrow for two bars side by side, so there is nothing to draw")
    return rc_drawings.dxf(report)


def bar_size_choice(args):
    sizes = {"beam_bar": args.beam_bar, "column_bar": args.column_bar, "tie_bar": args.tie_bar}
    return sizes if any(sizes.values()) else None


def add_beam_options(parser, scope: str) -> None:
    from .rc_bars import MAIN_SIZES, TIE_SIZES

    parser.add_argument("--concrete-strength", type=float,
                        help="design compressive strength of the concrete in MPa; with --rebar-yield and --bar-centre, size the "
                             f"reinforcement of every beam for the load combinations by KDS 14 20 20 and KDS 14 20 22, and check "
                             f"every beam-column joint{scope}")
    parser.add_argument("--rebar-yield", type=float, help="yield strength of the main bars of the beams in MPa")
    parser.add_argument("--stirrup-yield", type=float, help="yield strength of the stirrups in MPa (default: that of the main bars)")
    parser.add_argument("--bar-centre", type=float,
                        help="distance from the concrete face to the centre of the main bars in mm")
    parser.add_argument("--column-bars", type=int, metavar="N",
                        help="main bars along each column face, corners included (2 to 12); with the options above, also size every "
                             "column for axial force with bending in two directions, slenderness and shear")
    parser.add_argument("--beam-bar", choices=MAIN_SIZES,
                        help="size of the main bars of the beams; left out, the smallest size that keeps every beam in one layer")
    parser.add_argument("--column-bar", choices=MAIN_SIZES,
                        help="size of the main bars of the columns; left out, the smallest size that covers the required steel of "
                             "each story")
    parser.add_argument("--tie-bar", choices=TIE_SIZES,
                        help="size of the stirrups and the column ties; left out, the smallest size that keeps them at least "
                             "100 mm apart")


def design_choice(args):
    chosen = (args.design_system, args.seismic_class)
    if chosen == (None, None):
        if args.format in ("design-csv", "members-csv", "combinations-csv", "beams-csv", "columns-csv", "joints-csv", "beam-bars-csv",
                           "column-bars-csv", "beam-cutoffs-csv", "drawings-dxf"):
            raise ValueError(f"--format {args.format} requires --design-system and --seismic-class")
        return None
    if None in chosen:
        raise ValueError("For design values, supply --design-system together with --seismic-class")
    return {"system": args.design_system.replace("-", "_"), "seismic_class": args.seismic_class}


def spectrum_choice(args, bundled):
    site, design = site_or_values(args)
    if site is not None:
        return {SITE_KEY: site}
    if all(value is None for value in design) and args.model is None:
        return bundled
    if None in design:
        raise ValueError("Supply the design spectrum: --design-sds, --design-sd1 and --design-long-period")
    return dict(zip(("sds_g", "sd1_g", "long_period_s"), design))


def chosen_suite(args, bundled):
    files = {"x": args.records_x, "y": args.records_y}
    if args.model is None and not any(files.values()) and not args.names:
        return [(name, {axis: path.read_bytes() for axis, path in paths.items()}) for name, paths in bundled]
    if args.model is None or not any(files.values()):
        raise ValueError("Supply --model together with --records-x, --records-y or both")
    counts = {len(paths) for paths in files.values() if paths}
    if len(counts) != 1:
        raise ValueError("Supply the same number of records along X and Y, in the same order")
    count = counts.pop()
    names = args.names or [(files["x"] or files["y"])[index].stem for index in range(count)]
    if len(names) != count:
        raise ValueError("Supply one name for every record")
    return [(names[index], {axis: paths[index].read_bytes() for axis, paths in files.items() if paths}) for index in range(count)]


def report_writer(directory):
    if directory is None:
        return None
    directory.mkdir(exist_ok=True)
    if any(directory.iterdir()):
        raise ValueError("--reports-dir needs a new or empty folder")
    return lambda index, turned, raw: (directory / f"record-{index + 1:02d}{'-exchanged' if turned else ''}.json").write_bytes(raw)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="windforma")
    commands = parser.add_subparsers(dest="action", required=True)
    benchmark = commands.add_parser("pressure-benchmark", help="score held-out mean and extreme facade Cp")
    modes = benchmark.add_mutually_exclusive_group()
    modes.add_argument("--predictions", type=Path, help="score a CSV containing all held-out predictions")
    modes.add_argument("--baseline-csv", action="store_true", help="write the reference predictions as a submission CSV")
    modes.add_argument("--export-data", type=Path, help="copy the frozen split, native face tables and receipts into a new directory")
    launcher_help = ("how OpenFOAM starts: auto (native install, else Docker), native, docker, "
                     "or the path of a launcher script")
    workspace = commands.add_parser("workspace", help="serve the workspace for a browser on this computer")
    workspace.add_argument("--root", type=Path, default=Path("runs"), help="directory containing case folders")
    workspace.add_argument("--port", type=int, default=8765, help="local HTTP port")
    workspace.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"), help=launcher_help)
    app = commands.add_parser("app", help="open the workspace in a desktop window, or in the browser without one")
    app.add_argument("--root", type=Path, default=Path("runs"), help="directory containing case folders")
    app.add_argument("--port", type=int, default=0, help="local HTTP port; 0 picks a free one")
    app.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"), help=launcher_help)
    app.add_argument("--browser", action="store_true", help="use the default browser even when a window toolkit is installed")
    for action, help_text in (
        ("prepare", "write an OpenFOAM case"),
        ("run", "generate, solve and summarize an OpenFOAM case"),
    ):
        command = commands.add_parser(action, help=help_text)
        command.add_argument("config", type=Path, help="building, wind and solver settings (TOML)")
        command.add_argument("--case", type=Path, required=True, help="new case directory")
        if action == "run":
            command.add_argument(
                "--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"),
                help="optional executable accepting CASE_DIRECTORY COMMAND [ARG ...]",
            )
            command.add_argument(
                "--require-converged", action="store_true",
                help="return status 2 if the residual or load stability checks fail",
            )
    transient = commands.add_parser("run-transient", help="run a rectangular fixed-step URANS or DFSEM LES experiment")
    transient.add_argument("config", type=Path, help="building, wind and mesh settings (TOML)")
    transient.add_argument("--case", type=Path, required=True, help="new case directory")
    transient.add_argument("--dfsem", type=Path, help="TOML inlet statistics for experimental Smagorinsky LES")
    stl_transient = commands.add_parser("run-stl-transient", help="run physical time on a freshly checked STL mesh")
    stl_transient.add_argument("case", type=Path, help="checked imported mesh without solver outputs")
    for command in (transient, stl_transient):
        command.add_argument("--time-step-s", type=float, required=True, help="fixed time step in model seconds")
        command.add_argument("--steps", type=int, required=True, help="number of physical time steps")
        command.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    time_loads = commands.add_parser("transient-load-window", help="report modeled load statistics over physical time")
    time_loads.add_argument("case", type=Path, help="completed transient case")
    time_loads.add_argument("--start-s", type=float, required=True, help="first model time to include")
    time_loads.add_argument("--end-s", type=float, required=True, help="last model time to include")
    time_series = commands.add_parser("export-transient-series", help="write synchronous time and structural loads as SI CSV")
    time_series.add_argument("case", type=Path, help="completed transient case")
    time_series.add_argument("--start-s", type=float, required=True)
    time_series.add_argument("--end-s", type=float, required=True)
    time_mesh = commands.add_parser("audit-transient-courant", help="verify fixed-step Courant observations")
    time_mesh.add_argument("case", type=Path, help="completed transient case")
    time_mesh.add_argument("--maximum-courant", type=float, help="return status 2 if any step exceeds this limit")
    time_comparison = commands.add_parser("compare-transient-steps", help="compare model loads on a fixed mesh at two time steps")
    time_comparison.add_argument("coarse", type=Path, help="transient case with the larger time step")
    time_comparison.add_argument("refined", type=Path, help="matched transient case with the smaller time step")
    time_comparison.add_argument("--start-s", type=float, required=True)
    time_comparison.add_argument("--end-s", type=float, required=True)
    force_benchmark = commands.add_parser("benchmark-transient-force", help="compare pressure-force peaks on equal model-time blocks")
    force_benchmark.add_argument("case", type=Path, help="completed rectangular transient case")
    force_benchmark.add_argument("reference", type=Path, help="reference model-time force coefficient CSV")
    force_benchmark.add_argument("metadata", type=Path, help="reference conditions and SHA-256 as JSON")
    force_benchmark.add_argument("--model-start-s", type=float, required=True, help="exclude startup before this model time")
    force_benchmark.add_argument("--reference-start-s", type=float, required=True, help="start time in the independent reference record")
    force_benchmark.add_argument("--block-duration-s", type=float, required=True, help="same non-overlapping block duration for both records")
    force_benchmark.add_argument("--blocks", type=int, required=True, help="number of complete blocks per record")
    force_benchmark.add_argument("--spectrum-segment-samples", type=int, help="samples per Hann-tapered Welch segment")
    force_benchmark.add_argument("--band-edges-hz", type=float, nargs="+", default=(), help="edges for integrated spectral bands in model Hz")
    force_benchmark.add_argument("--duration-sweep-s", type=float, nargs="+", default=(), help="block durations for a sampled peak sensitivity check")
    force_benchmark.add_argument("--save-diagnostics", action="store_true", help="save the JSON in the case for the workspace")
    prepared_command = commands.add_parser("run-prepared", help="solve a prepared rectangular building case")
    prepared_command.add_argument("case", type=Path, help="case from prepare or the workspace")
    prepared_command.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    prepared_command.add_argument("--require-converged", action="store_true")
    report_command = commands.add_parser("report", help="regenerate reports from a solved case")
    report_command.add_argument("case", type=Path, help="existing Windforma case directory")
    report_command.add_argument(
        "--require-converged", action="store_true",
        help="return status 2 if the residual or load stability checks fail",
    )
    compare_command = commands.add_parser("compare", help="compare two reports for the same building and wind")
    compare_command.add_argument("baseline", type=Path, help="baseline case directory")
    compare_command.add_argument("candidate", type=Path, help="candidate case directory")
    study_command = commands.add_parser("grid-study", help="analyze three successively refined grids")
    study_command.add_argument("cases", type=Path, nargs=3, help="three case directories in any order")
    taps_command = commands.add_parser("sample-pressure", help="sample facade pressures at supplied tap coordinates")
    taps_command.add_argument("case", type=Path, help="existing solved Windforma case")
    taps_command.add_argument("taps", type=Path, help="CSV of ID, facade and coordinates")
    benchmark = commands.add_parser("benchmark-pressure", help="compare CFD pressure coefficients with observations")
    benchmark.add_argument("case", type=Path, help="existing solved Windforma case")
    benchmark.add_argument("observations", type=Path, help="tap CSV with an observed_cp column")
    design = commands.add_parser("design-wind", help="calculate wind pressure, wall loads and flat-roof uplift")
    design.add_argument("inputs", type=Path, help="Windforma wind design TOML")
    design.add_argument("--format", choices=("json", "profile-csv", "wall-csv", "cladding-csv", "roof-csv"), default="json")
    facade_benchmark = commands.add_parser("benchmark-facade-means", help="compare facade-area mean Cp with observations")
    facade_benchmark.add_argument("case", type=Path, help="solved rectangular building case")
    facade_benchmark.add_argument("observations", type=Path, help="CSV with facade and observed_area_mean_cp")
    facade_benchmark.add_argument("--source", required=True, help="citation and source identifier")
    facade_benchmark.add_argument("--dataset-kind", choices=DATASET_KINDS, required=True)
    facade_benchmark.add_argument("--building-frame-rotation-deg", type=float,
                                  help="counterclockwise STL rotation from the observation frame")
    facade_benchmark.add_argument("--inlet-reference", action="store_true",
                                  help="subtract the native inlet-centerline pressure at each wall face height")
    facade_benchmark.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    comparison = commands.add_parser("compare-facade-means", help="combine matching results for pressure validation")
    comparison.add_argument("reports", nargs="+", metavar="LABEL=REPORT", help="named facade benchmark JSON reports")
    tpu_mat = commands.add_parser("inspect-tpu-mat", help="summarize a local TPU wind tunnel pressure record")
    tpu_mat.add_argument("record", type=Path)
    tpu_mat.add_argument("--family", choices=TPU_FAMILIES, required=True)
    bands = commands.add_parser("pressure-bands", help="integrate facade pressure into height bands")
    bands.add_argument("case", type=Path, help="existing solved Windforma case")
    bands.add_argument("--edges", nargs="+", type=float, required=True, help="band edges in metres")
    directions = commands.add_parser("prepare-directions", help="prepare multiple wind directions")
    directions.add_argument("config", type=Path, help="base building, wind and solver settings")
    directions.add_argument("--study", type=Path, required=True, help="new study directory")
    directions.add_argument("--angles", nargs="+", type=float, required=True, help="wind directions in degrees")
    run_study = commands.add_parser("run-directions", help="solve the cases in a directional study")
    run_study.add_argument("study", type=Path, help="prepared study directory")
    run_study.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    run_study.add_argument("--require-converged", action="store_true")
    envelope = commands.add_parser("direction-envelope", help="report governing directions and load ranges")
    envelope.add_argument("study", type=Path, help="solved directional study directory")
    add_envelope_limits(envelope)
    cladding = commands.add_parser("pressure-envelope", help="report governing tap pressures across directions")
    cladding.add_argument("study", type=Path, help="solved directional study directory")
    cladding.add_argument("taps", type=Path, help="tap coordinates CSV")
    add_envelope_limits(cladding)
    pair = commands.add_parser("wind-coherence", help="compare turbulence at two synchronized probes")
    pair.add_argument("probe_a", type=Path, help="reference probe CSV with time_s and along_wind_m_s")
    pair.add_argument("probe_b", type=Path, help="second probe CSV on the same clock")
    pair.add_argument("--source", required=True, help="record citation or instrument pair")
    pair.add_argument("--kind", required=True, choices=DATASET_KINDS)
    pair.add_argument("--separation-m", required=True, type=float, help="probe spacing in metres")
    pair.add_argument("--orientation", required=True, choices=ORIENTATIONS)
    pair.add_argument("--segment-samples", type=int, help="Welch segment length, a power of two from 8 to 4096")
    record = commands.add_parser("wind-record", help="calculate turbulence and moving-average speeds from a velocity record")
    record.add_argument("csv", type=Path, help="CSV with time_s and along_wind_m_s")
    record.add_argument("--source", required=True, help="instrument, dataset citation or synthetic generator")
    record.add_argument("--kind", choices=DATASET_KINDS, required=True)
    record.add_argument("--height-m", type=float, required=True, help="measurement height above ground")
    record.add_argument("--window-s", type=float, help="duration of the moving average in seconds")
    inlet = commands.add_parser("inlet-profile", help="evaluate the configured inlet profiles at given heights")
    inlet.add_argument("config", type=Path, help="case TOML")
    inlet.add_argument("--heights", nargs="+", type=float, required=True, help="heights above ground in metres")
    inlet_benchmark = commands.add_parser("benchmark-inlet", help="check a prescribed inlet against measured approach flow")
    inlet_benchmark.add_argument("config", type=Path, help="case TOML")
    inlet_benchmark.add_argument("observations", type=Path, help="CSV with height_m,mean_speed_m_s and optional k_m2_s2")
    inlet_benchmark.add_argument("--source", required=True, help="citation for the observations")
    inlet_benchmark.add_argument("--dataset-kind", required=True, choices=DATASET_KINDS)
    inlet_fit = commands.add_parser("fit-inlet-roughness", help="fit neutral inlet roughness at a fixed reference speed")
    inlet_fit.add_argument("config", type=Path, help="case TOML")
    inlet_fit.add_argument("observations", type=Path, help="measured inlet height and speed CSV")
    inlet_fit.add_argument("--roughness-bounds-m", nargs=2, type=float, metavar=("MIN", "MAX"), required=True)
    inlet_fit.add_argument("--fit-heights-m", nargs=2, type=float, metavar=("MIN", "MAX"))
    audit = commands.add_parser("audit-inlet", help="check exported inlet fields against the input profile")
    inlet_flux = commands.add_parser("audit-inlet-flux", help="integrate the inlet velocity and reference profiles")
    inlet_flux.add_argument("case", type=Path)
    inlet_flux.add_argument("--surface", type=Path, help="use an explicit final inlet.vtp export")
    open_flux = commands.add_parser("audit-open-boundary-flux", help="check volume balance from exported velocities")
    open_flux.add_argument("case", type=Path)
    audit.add_argument("case", type=Path, help="existing solved Windforma case")
    audit.add_argument("surface", type=Path, help="ASCII inlet VTP at the final iteration")
    empty = commands.add_parser("run-abl", help="solve an empty atmospheric boundary-layer domain")
    empty.add_argument("config", type=Path, help="base case TOML defining the domain and wind")
    empty.add_argument("--case", type=Path, required=True)
    empty.add_argument("--ground-map", type=Path, help="georeferenced raster of aerodynamic roughness lengths (JSON)")
    empty.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    empty.add_argument("--require-converged", action="store_true")
    profiles = commands.add_parser("sample-abl", help="sample final empty-domain fields at ABL stations")
    profiles.add_argument("case", type=Path, help="solved empty-domain case")
    profiles.add_argument("--fractions", type=float, nargs="+", required=True)
    profiles.add_argument("--heights", type=float, nargs="+", required=True)
    profiles.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    drift = commands.add_parser("audit-abl", help="assess downstream deviation from the prescribed inlet")
    drift.add_argument("case", type=Path, help="solved empty-domain case")
    drift.add_argument("probes", type=Path, help="JSON emitted by sample-abl")
    drift.add_argument("--max-speed-error-percent", type=float)
    compare_abl = commands.add_parser("compare-abl", help="compare two matched empty-domain profile audits")
    compare_abl.add_argument("baseline_case", type=Path)
    compare_abl.add_argument("baseline_probes", type=Path)
    compare_abl.add_argument("candidate_case", type=Path)
    compare_abl.add_argument("candidate_probes", type=Path)
    compare_abl.add_argument("--vary-ground-roughness", action="store_true",
                             help="compare signed profiles with matched cases that vary only ground roughness")
    stl = commands.add_parser("inspect-stl", help="measure and check imported STL geometry")
    stl.add_argument("geometry", type=Path, help="ASCII or binary STL")
    stl.add_argument("--scale-to-metres", type=float, required=True, help="metres per source unit")
    projection = commands.add_parser("project-stl", help="measure the wind-facing silhouette of an STL")
    projection.add_argument("geometry", type=Path)
    projection.add_argument("--scale-to-metres", type=float, required=True)
    projection.add_argument("--angles", nargs="+", type=float, required=True)
    check_geometry = commands.add_parser("check-stl", help="check STL shell topology and orientation")
    check_geometry.add_argument("geometry", type=Path)
    check_geometry.add_argument("--scale-to-metres", type=float, required=True)
    cad = commands.add_parser("normalize-stl", help="convert, center and ground a closed building STL")
    cad.add_argument("geometry", type=Path)
    cad.add_argument("--output", type=Path, required=True)
    cad.add_argument("--scale-to-metres", type=float, required=True)
    tap_transform = commands.add_parser("normalize-stl-taps", help="apply an STL normalization to tap coordinates")
    tap_transform.add_argument("taps", type=Path, help="CSV with id, x, y, z in the STL source units")
    tap_transform.add_argument("transform", type=Path, help="JSON emitted by normalize-stl")
    tap_transform.add_argument("--output", type=Path, required=True)
    context_transform = commands.add_parser("normalize-stl-context", help="apply the target STL coordinate frame to surroundings")
    context_transform.add_argument("geometry", type=Path)
    context_transform.add_argument("transform", type=Path, help="JSON emitted by normalize-stl for the target")
    context_transform.add_argument("--output", type=Path, required=True)
    native_stl = commands.add_parser("check-stl-native", help="validate a metre-scale STL with OpenFOAM")
    native_stl.add_argument("geometry", type=Path)
    native_stl.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    native_stl.add_argument("--log", type=Path, help="save the surfaceCheck output to a new file")
    stl_mesh = commands.add_parser("mesh-stl", help="build an OpenFOAM fluid mesh around a normalized STL")
    stl_mesh.add_argument("config", type=Path, help="case TOML for wind, domain, and resolution")
    stl_mesh.add_argument("geometry", type=Path, help="centered, grounded STL in metres")
    stl_mesh.add_argument("--case", type=Path, required=True)
    stl_mesh.add_argument("--context-stl", type=Path, help="surrounding geometry in the target STL coordinate frame")
    stl_mesh.add_argument("--context-refinement-level", type=int)
    add_stl_refinement_arguments(stl_mesh)
    stl_mesh.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    stl_directions = commands.add_parser("prepare-stl-directions", help="prepare imported meshes for wind directions")
    stl_directions.add_argument("config", type=Path)
    stl_directions.add_argument("geometry", type=Path, help="centered, grounded STL in metres")
    stl_directions.add_argument("--study", type=Path, required=True)
    stl_directions.add_argument("--angles", nargs="+", type=float, required=True)
    stl_directions.add_argument("--context-stl", type=Path, help="fixed surrounding geometry for every wind direction")
    stl_directions.add_argument("--context-refinement-level", type=int)
    add_stl_refinement_arguments(stl_directions)
    run_stl_study = commands.add_parser("run-stl-directions", help="mesh and solve an imported directional study")
    run_stl_study.add_argument("study", type=Path)
    run_stl_study.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    run_stl_study.add_argument("--require-converged", action="store_true")
    run_stl_study.add_argument("--angles", nargs="+", type=float, help="run only these prepared directions in order")
    stl_status = commands.add_parser("status-stl-directions", help="inspect the progress of an imported study")
    stl_status.add_argument("study", type=Path)
    stl_status.add_argument("--require-converged", action="store_true")
    stl_envelope = commands.add_parser("stl-direction-envelope", help="report signed loads across imported directions")
    stl_envelope.add_argument("study", type=Path)
    add_envelope_limits(stl_envelope)
    stl_cladding = commands.add_parser("stl-pressure-envelope", help="report pressures across imported directions")
    stl_cladding.add_argument("study", type=Path)
    stl_cladding.add_argument("taps", type=Path, help="CSV with id, x_m, y_m, z_m")
    stl_cladding.add_argument("--max-distance-m", type=float, required=True)
    add_envelope_limits(stl_cladding)
    flow_envelope = commands.add_parser("stl-flow-envelope", help="compare velocity near the building across directions")
    flow_benchmark = commands.add_parser("benchmark-stl-flow", help="compare flow probes with observed mean velocity")
    flow_benchmark.add_argument("case", type=Path)
    flow_benchmark.add_argument("probes", type=Path, help="JSON from sample-stl-flow")
    flow_benchmark.add_argument("observations", type=Path, help="CSV with id,x_m,y_m,z_m,u_m_s,v_m_s,w_m_s")
    flow_benchmark.add_argument("--source", required=True, help="citation for the observational dataset")
    flow_benchmark.add_argument("--dataset-kind", required=True, choices=DATASET_KINDS)
    grid_flow = commands.add_parser("benchmark-stl-flow-grid", help="compare mean-flow observations across three grids")
    grid_flow.add_argument("observations", type=Path, help="observed mean-velocity CSV")
    grid_flow.add_argument("--run", type=Path, nargs=2, action="append", required=True, metavar=("CASE", "PROBES"))
    grid_flow.add_argument("--source", required=True, help="citation for the observational dataset")
    grid_flow.add_argument("--dataset-kind", required=True, choices=DATASET_KINDS)
    flow_envelope.add_argument("study", type=Path)
    flow_envelope.add_argument("points", type=Path, help="CSV with id, x_m, y_m, z_m")
    flow_envelope.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    add_envelope_limits(flow_envelope)
    section_envelope = commands.add_parser("stl-section-envelope", help="compare structural section loads across directions")
    section_envelope.add_argument("study", type=Path)
    section_envelope.add_argument("--elevations", nargs="+", type=float, required=True)
    section_envelope.add_argument("--reference-xy-m", nargs=2, type=float, default=(0, 0), metavar=("X", "Y"))
    add_envelope_limits(section_envelope)
    context_study = commands.add_parser("compare-stl-context-studies", help="compare matched surroundings by direction")
    context_study.add_argument("baseline_study", type=Path)
    context_study.add_argument("candidate_study", type=Path)
    add_envelope_limits(context_study)
    climate = commands.add_parser("stl-wind-climate", help="estimate mean-speed exceedance from binned reference wind")
    climate.add_argument("envelope", type=Path, help="JSON emitted by stl-flow-envelope")
    climate.add_argument("climate", type=Path, help="CSV of wind direction, reference speed, and hours")
    climate.add_argument("--reference-height-m", type=float, required=True)
    climate.add_argument("--speed-thresholds", type=float, nargs="+", required=True, help="mean wind speeds in m/s")
    climate.add_argument("--require-converged", action="store_true")
    climate.add_argument("--maximum-interpolation-gap-deg", type=float,
                         help="allow linear speed-ratio interpolation within this angle limit")
    qualify_climate = commands.add_parser("qualify-stl-wind-climate", help="apply project mean wind-speed limits")
    qualify_climate.add_argument("report", type=Path, help="JSON emitted by stl-wind-climate")
    qualify_climate.add_argument("criteria", type=Path, help="project exceedance limits in TOML")
    mesh_report = commands.add_parser("report-stl-mesh", help="audit the resulting fluid mesh and patches")
    mesh_report.add_argument("case", type=Path)
    mesh_compare = commands.add_parser("compare-stl-mesh", help="compare two matching imported fluid meshes")
    mesh_compare.add_argument("baseline", type=Path)
    mesh_compare.add_argument("candidate", type=Path)
    stl_grid = commands.add_parser("stl-grid-study", help="estimate load sensitivity on three imported grids")
    stl_grid.add_argument("cases", type=Path, nargs=3, help="three solved cases of the same imported building")
    stl_grid_taps = commands.add_parser("stl-pressure-grid-study", help="compare tap Cp across three imported grids")
    stl_grid_taps.add_argument("cases", type=Path, nargs=3)
    stl_grid_taps.add_argument("--taps", type=Path, required=True, help="CSV with id, x_m, y_m, z_m")
    stl_grid_taps.add_argument("--max-distance-m", type=float, required=True)
    cad_solve = commands.add_parser("run-stl", help="solve a fresh imported STL fluid mesh")
    cad_solve.add_argument("case", type=Path)
    cad_solve.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    cad_solve.add_argument("--require-converged", action="store_true")
    cad_pressure = commands.add_parser("audit-stl-pressure", help="integrate imported-wall VTK pressures")
    cad_pressure.add_argument("case", type=Path)
    cad_pressure.add_argument("--patch", choices=("building", "context"), default="building")
    cad_taps = commands.add_parser("sample-stl-pressure", help="sample imported-building pressure at coordinates")
    cad_taps.add_argument("case", type=Path)
    cad_taps.add_argument("taps", type=Path, help="CSV with id, x_m, y_m, z_m")
    cad_taps.add_argument("--max-distance-m", type=float, required=True)
    tap_bands = commands.add_parser("benchmark-stl-tap-bands", help="localize rectangular facade Cp errors by height")
    tap_bands.add_argument("case", type=Path)
    tap_bands.add_argument("observations", type=Path, help="CSV with facade, ID, observed_cp and coordinates in the mesh frame")
    tap_bands.add_argument("--source", required=True)
    tap_bands.add_argument("--max-distance-m", type=float, required=True)
    tap_bands.add_argument("--building-frame-rotation-deg", type=float, required=True)
    tap_bands.add_argument("--pressure-reference", choices=("outlet-gauge", "inlet-centerline"), required=True)
    tap_bands.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    flow_probes = commands.add_parser("sample-stl-flow", help="probe imported-building flow inside the domain")
    flow_probes.add_argument("case", type=Path)
    flow_probes.add_argument("points", type=Path, help="CSV with id, x_m, y_m, z_m")
    flow_probes.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    stl_benchmark = commands.add_parser("benchmark-stl-pressure", help="compare imported wall Cp with observations")
    stl_benchmark.add_argument("case", type=Path)
    stl_benchmark.add_argument("observations", type=Path, help="tap CSV with an observed_cp column")
    stl_benchmark.add_argument("--max-distance-m", type=float, required=True)
    stl_benchmark.add_argument("--maximum-rmse-cp", type=float)
    stl_benchmark.add_argument("--metadata", type=Path, help="TOML declaring the source and matching conditions")
    cad_report = commands.add_parser("report-stl", help="regenerate imported geometry reports and audits")
    cad_report.add_argument("case", type=Path)
    cad_report.add_argument("--require-converged", action="store_true")
    archive = commands.add_parser("archive-stl-case", help="bundle a solved imported case for independent review")
    archive.add_argument("case", type=Path)
    archive.add_argument("--output", type=Path, required=True)
    verify_archive = commands.add_parser("verify-stl-archive", help="verify an imported case archive and snapshots")
    verify_archive.add_argument("archive", type=Path)
    blockage = commands.add_parser("audit-stl-blockage", help="measure imported silhouette blockage at the inlet")
    blockage.add_argument("case", type=Path)
    blockage.add_argument("--maximum-blockage-percent", type=float)
    blockage.add_argument("--blockage-scope", choices=("target", "scene"), default="target")
    cad_bands = commands.add_parser("stl-pressure-bands", help="integrate imported-building loads by elevation")
    cad_bands.add_argument("case", type=Path)
    cad_bands.add_argument("--edges", type=float, nargs="+", required=True)
    sections = commands.add_parser("stl-section-loads", help="report pressure resultants above structural elevations")
    sections.add_argument("case", type=Path)
    sections.add_argument("--elevations", nargs="+", type=float, required=True)
    sections.add_argument("--reference-xy-m", nargs=2, type=float, default=(0, 0), metavar=("X", "Y"))
    sections.add_argument("--require-converged", action="store_true")
    stories = commands.add_parser("stl-story-loads", help="transfer wall pressures to a structural story schedule")
    stories.add_argument("case", type=Path)
    stories.add_argument("schedule", type=Path)
    stories.add_argument("--require-converged", action="store_true")
    comparison = commands.add_parser("compare-building-responses", help="compare two saved structural response records")
    comparison.add_argument("baseline", type=Path)
    comparison.add_argument("candidate", type=Path)
    comparison.add_argument("--format", choices=("json", "html"), default="json", help="machine-readable result or offline report")
    comparison.add_argument("--drift-limit-pct", help="assess each component against a project limit in percent")
    comparison.add_argument("--require-candidate-within-limit", action="store_true",
                            help="exit with status 2 when the candidate exceeds the entered drift limit")
    comparison.add_argument("--axis", choices=("x", "y"), help="axis for the HTML chart (default: y)")
    comparison.add_argument("--story", help="attachment ID for the HTML chart (default: highest)")
    comparison.add_argument("--quantity", choices=("displacement", "drift"), help="HTML chart quantity (default: displacement)")
    response = commands.add_parser("verify-building-response", help="compare a simultaneous wind load response to cantilever theory and OpenSees")
    response.add_argument("--case", type=Path, help="solved STL case (default: bundled 45-degree tower)")
    response.add_argument("--loads", type=Path, help="simultaneous structural load CSV")
    response.add_argument("--schedule", type=Path, help="node schedule CSV")
    response.add_argument("--model", type=Path, help="cantilever mass, stiffness, damping and timing JSON")
    response.add_argument("--load-case", help="select a single case from the loads CSV")
    response.add_argument("--format", choices=("json", "history-csv"), default="json")
    frame = commands.add_parser("analyze-frame", help="analyze a rigid-diaphragm OpenSees moment frame under CFD story loads")
    frame.add_argument("--case", type=Path, help="solved STL case (default: bundled 45-degree tower)")
    frame.add_argument("--loads", type=Path, help="simultaneous structural load CSV")
    frame.add_argument("--schedule", type=Path, help="floor node schedule CSV")
    frame.add_argument("--model", type=Path, help="column lines, sections, masses, damping and timing JSON")
    frame.add_argument("--load-case", help="select a single case from the loads CSV")
    frame.add_argument("--drift-limit-pct", help="assess peak story drift against a project limit in percent")
    frame.add_argument("--require-within-limit", action="store_true",
                       help="exit with status 2 when any story exceeds the entered drift limit")
    frame.add_argument("--live-load", type=float,
                       help="live load of every floor below the roof in kN/m²; with --wind-load-multiplier, combine the member "
                            "forces of the wind with gravity by KDS 41 12 00 1.7.1")
    frame.add_argument("--roof-live-load", type=float, help="roof live load in kN/m² (default: 0 when --live-load is given)")
    add_use_options(frame)
    add_snow_options(frame)
    frame.add_argument("--wind-load-multiplier", type=float,
                       help="design wind load W divided by the CFD story loads: the gust effect factor of your wind load "
                            "calculation, times the square of design speed over CFD reference speed where they differ")
    add_beam_options(frame, "")
    frame.add_argument("--format", choices=("json", "history-csv", "member-csv", "combinations-csv", "beams-csv", "columns-csv",
                                            "joints-csv", "beam-bars-csv", "column-bars-csv", "beam-cutoffs-csv", "drawings-dxf"),
                       default="json",
                       help="combinations-csv lists every member force under each load combination with wind and gravity; "
                            "beams-csv the required reinforcement of every beam; columns-csv that of every column; joints-csv "
                            "the shear check of every beam-column joint; beam-bars-csv and column-bars-csv the bars placed in them; "
                            "beam-cutoffs-csv where the beam bars may end; drawings-dxf the reinforcement drawings for a CAD program")
    ground = commands.add_parser("analyze-ground-motion",
                                 help="run a linear earthquake time history of a rigid-diaphragm OpenSees moment frame")
    ground.add_argument("--model", type=Path, help="story heights, masses, column lines, sections, damping and optional P-Δ gravity factor JSON "
                                              "(default: bundled ten-story frame)")
    ground.add_argument("--record-x", type=Path, help="ground acceleration along X: PEER AT2 or CSV with time_s and acceleration_g")
    ground.add_argument("--record-y", type=Path, help="ground acceleration along Y in the same format and time step")
    ground.add_argument("--format", choices=("json", "history-csv", "members-csv"), default="json",
                        help="members-csv lists the largest elastic force of every column and beam during the record")
    suite = commands.add_parser("analyze-ground-motion-suite",
                                help="run one frame through several earthquake records and take their mean or largest response")
    suite.add_argument("--model", type=Path, help="the model JSON of analyze-ground-motion (default: bundled ten-story frame)")
    suite.add_argument("--records-x", type=Path, nargs="+", default=[],
                       help="ground accelerations along X, one file per record (default: seven bundled synthetic records)")
    suite.add_argument("--records-y", type=Path, nargs="+", default=[],
                       help="ground accelerations along Y in the same order as --records-x")
    suite.add_argument("--names", nargs="+", help="a name for every record (default: the file name without its extension)")
    suite.add_argument("--scaling", choices=("suite-mean", "each-record"), default="suite-mean",
                       help="scale the mean spectrum of the suite to the design spectrum, or every record on its own")
    suite.add_argument("--exchange-components", action="store_true",
                       help="analyse every record a second time with its X and Y components exchanged and keep the larger peak")
    suite.add_argument("--reports-dir", type=Path,
                       help="new or empty folder that receives the full time history of every record as record-01.json, ...")
    suite.add_argument("--design-system", choices=tuple(key.replace("_", "-") for key in SYSTEMS),
                       help="state KDS 41 17 00:2022 design values for this seismic force-resisting system (needs a design spectrum "
                            "and at least three records)")
    suite.add_argument("--seismic-class", choices=tuple(CLASSES), help="KDS seismic class of the building: special, i or ii")
    suite.add_argument("--format", choices=("json", "story-csv", "design-csv", "members-csv", "combinations-csv", "beams-csv",
                                            "columns-csv", "joints-csv", "beam-bars-csv", "column-bars-csv", "beam-cutoffs-csv", "drawings-dxf"),
                       default="json",
                       help="members-csv lists the design forces of every column and beam with the peak of every record; "
                            "combinations-csv their strength design load combinations with gravity; beams-csv the required "
                            "reinforcement of every beam; columns-csv that of every column; joints-csv "
                            "the shear check of every beam-column joint; beam-bars-csv and column-bars-csv the bars placed in them; "
                            "beam-cutoffs-csv where the beam bars may end; drawings-dxf the reinforcement drawings for a CAD program")
    for seismic in (ground, suite):
        seismic.add_argument("--drift-limit-pct", help="assess peak story drift against a project limit in percent")
        seismic.add_argument("--require-within-limit", action="store_true",
                             help="exit with status 2 when any story exceeds the entered drift limit")
        seismic.add_argument("--design-sds", type=float,
                             help="scale the records to a design spectrum: short-period acceleration SDS in g")
        seismic.add_argument("--design-sd1", type=float, help="design spectral acceleration at 1 s, SD1, in g")
        seismic.add_argument("--design-long-period", type=float, help="long-period transition TL of the design spectrum in s")
        add_site_options(seismic)
        seismic.add_argument("--scaling-range", type=float, nargs=2, metavar=("LOWER", "UPPER"), default=DEFAULT_PERIOD_FACTORS,
                             help="scaling period range as factors of the fundamental period (default: 0.2 1.5)")
        seismic.add_argument("--scaling-ratio", type=float, default=DEFAULT_REQUIRED_RATIO,
                             help="smallest allowed ratio of the scaled record spectrum to the design spectrum (default: 1)")
    modal = commands.add_parser("analyze-response-spectrum",
                                help="combine the vibration modes of a rigid-diaphragm OpenSees moment frame to a design spectrum")
    modal.add_argument("--model", type=Path, help="the model JSON of analyze-ground-motion (default: bundled ten-story frame)")
    modal.add_argument("--design-sds", type=float, help="short-period design spectral acceleration SDS in g")
    modal.add_argument("--design-sd1", type=float, help="design spectral acceleration at 1 s, SD1, in g")
    modal.add_argument("--design-long-period", type=float, help="long-period transition TL of the design spectrum in s")
    add_site_options(modal)
    modal.add_argument("--combination", choices=("cqc", "srss"), default="cqc",
                       help="combine the modal peaks by the complete quadratic combination or the square root of the sum of squares")
    modal.add_argument("--drift-limit-pct", help="assess story drift against a project limit in percent")
    modal.add_argument("--require-within-limit", action="store_true",
                       help="exit with status 2 when any story exceeds the entered drift limit")
    modal.add_argument("--design-system", choices=tuple(key.replace("_", "-") for key in SYSTEMS),
                       help="state KDS 41 17 00:2022 design values for this seismic force-resisting system")
    modal.add_argument("--seismic-class", choices=tuple(CLASSES), help="KDS seismic class of the building: special, i or ii")
    for combined in (suite, modal):
        combined.add_argument("--live-load", type=float,
                              help="live load of every floor below the roof in kN/m²; with a design system, combine the member "
                                   "forces with gravity by KDS 41 12 00 1.7.1")
        combined.add_argument("--roof-live-load", type=float,
                              help="roof live load in kN/m² (default: 0 when --live-load is given)")
        add_use_options(combined)
        combined.add_argument("--storage", action="store_true",
                              help="the floors store goods: check that the model counts a quarter of the live load as mass (KDS 41 17 00, 7.2.1)")
        add_snow_options(combined)
        add_beam_options(combined, "; for the intermediate moment frame also by KDS 14 20 80 4.3, for the special moment "
                                   "frame by 4.4 to 4.6, with --column-bars; not for a steel frame")
    modal.add_argument("--format", choices=("json", "story-csv", "modes-csv", "design-csv", "members-csv", "combinations-csv",
                                            "beams-csv", "columns-csv", "joints-csv", "beam-bars-csv", "column-bars-csv", "beam-cutoffs-csv", "drawings-dxf"),
                       default="json",
                       help="members-csv lists the design forces of every column and beam, combined over the two directions; "
                            "combinations-csv their strength design load combinations with gravity; beams-csv the required "
                            "reinforcement of every beam; columns-csv that of every column; joints-csv "
                            "the shear check of every beam-column joint; beam-bars-csv and column-bars-csv the bars placed in them; "
                            "beam-cutoffs-csv where the beam bars may end; drawings-dxf the reinforcement drawings for a CAD program")
    site = commands.add_parser("design-spectrum",
                               help="work out SDS and SD1 of KDS 41 17 00:2022 from the seismic zone and the site class")
    add_site_options(site, required=True)
    weigh = commands.add_parser("floor-weight", help="work out the mass of every floor from its slab, finishes and walls, and print the building model with it")
    weigh.add_argument("--model", type=Path, required=True, help="building model JSON of the earthquake analyses; its story masses are replaced")
    weigh.add_argument("--slab-mm", type=float, required=True, help="slab thickness in mm")
    weigh.add_argument("--finishes", type=float, required=True, help="finishes, ceiling and services of a floor in kN/m²")
    weigh.add_argument("--roof-finishes", type=float, help="the same on the roof in kN/m² (default: as on the floors)")
    weigh.add_argument("--partitions", type=float, default=0.0, help="partition walls in kN/m² of floor: 0.5 or more, or 0 without them (default: 0)")
    weigh.add_argument("--facade", type=float, default=0.0, help="outer walls in kN/m² of wall (default: 0)")
    weigh.add_argument("--frame", choices=("concrete", "steel"), default="concrete", help="material of the beams and columns (default: concrete)")
    gust = commands.add_parser("analyze-gust", help="run a linear gust time history of the OpenSees frame under CFD story loads")
    gust.add_argument("--case", type=Path, help="solved STL case (default: bundled 45-degree tower)")
    gust.add_argument("--loads", type=Path, help="simultaneous structural load CSV")
    gust.add_argument("--schedule", type=Path, help="floor node schedule CSV")
    gust.add_argument("--model", type=Path, help="column lines, sections, masses and damping JSON")
    gust.add_argument("--wind", type=Path, help="wind speed record CSV with time_s and along_wind_m_s (default: bundled record)")
    gust.add_argument("--load-case", help="select a single case from the loads CSV")
    gust.add_argument("--drift-limit-pct", help="assess peak story drift against a project limit in percent")
    gust.add_argument("--require-within-limit", action="store_true",
                      help="exit with status 2 when any story exceeds the entered drift limit")
    gust.add_argument("--format", choices=("json", "history-csv"), default="json")
    verify = commands.add_parser("verify-story-import", help="check a structural load CSV in OpenSees against native pressures")
    verify.add_argument("case", type=Path)
    verify.add_argument("loads", type=Path)
    verify.add_argument("schedule", type=Path)
    verify.add_argument("--load-case", help="select a named load case from a directional export")
    structural_csv = commands.add_parser("export-stl-story-loads", help="write one structural load case per direction")
    structural_csv.add_argument("study", type=Path)
    structural_csv.add_argument("schedule", type=Path)
    structural_csv.add_argument("--output", type=Path, required=True)
    structural_csv.add_argument("--require-converged", action="store_true")
    story_comparison = commands.add_parser("compare-stl-context-stories", help="compare structural nodes across matched scenes")
    story_comparison.add_argument("baseline", type=Path)
    story_comparison.add_argument("candidate", type=Path)
    story_comparison.add_argument("schedule", type=Path)
    story_comparison.add_argument("--require-converged", action="store_true")
    cad_copy = commands.add_parser("copy-stl-mesh", help="reuse a validated imported mesh in a new solver case")
    cad_copy.add_argument("source", type=Path)
    cad_copy.add_argument("--case", type=Path, required=True)
    cad_copy.add_argument("--iterations", type=int)
    cad_copy.add_argument("--ranks", type=int)
    cad_copy.add_argument("--turbulence-model", choices=RANS_MODELS)
    cad_copy.add_argument("--turbulence-advection", choices=STL_TURBULENCE_ADVECTION)
    cad_copy.add_argument("--inlet-roughness-length-m", type=float, help="override inlet z0 and retain the ground z0")
    cad_copy.add_argument("--ground-roughness-length-m", type=float, help="override ground z0")
    cad_copy.add_argument("--inlet-velocity-profile", type=Path, help="CSV of height_m and mean_speed_m_s")
    cad_coeff = commands.add_parser("stl-coefficients", help="compute imported load coefficients with a reference area")
    cad_coeff.add_argument("case", type=Path)
    area_choice = cad_coeff.add_mutually_exclusive_group(required=True)
    area_choice.add_argument("--reference-area-m2", type=float)
    area_choice.add_argument("--reference-area-from-silhouette", action="store_true",
                             help="use the normalized STL silhouette at the solved wind direction")
    cad_coeff.add_argument("--reference-length-m", type=float)
    cad_compare = commands.add_parser("compare-stl", help="compare matched imported building solves")
    cad_compare.add_argument("baseline", type=Path)
    cad_compare.add_argument("candidate", type=Path)
    cad_compare.add_argument("--require-converged", action="store_true")
    cad_compare.add_argument("--context-experiment", action="store_true",
                             help="require matched inputs and quantify the changes due to surrounding geometry")
    context_pressure = commands.add_parser("compare-stl-context-pressure", help="compare cladding pressures across scenes")
    context_pressure.add_argument("baseline", type=Path)
    context_pressure.add_argument("candidate", type=Path)
    context_pressure.add_argument("taps", type=Path)
    context_pressure.add_argument("--max-distance-m", type=float, required=True)
    context_pressure.add_argument("--require-converged", action="store_true")
    context_flow = commands.add_parser("compare-stl-context-flow", help="compare archived site flow under matched inputs")
    context_flow.add_argument("baseline", type=Path)
    context_flow.add_argument("baseline_probes", type=Path)
    context_flow.add_argument("candidate", type=Path)
    context_flow.add_argument("candidate_probes", type=Path)
    context_flow.add_argument("--require-converged", action="store_true")
    cad_yplus = commands.add_parser("audit-stl-yplus", help="check imported-wall area in a requested y+ range")
    cad_yplus.add_argument("case", type=Path)
    cad_yplus.add_argument("--minimum-y-plus", type=float, required=True)
    cad_yplus.add_argument("--maximum-y-plus", type=float, required=True)
    cad_yplus.add_argument("--surface", type=Path)
    cad_qualify = commands.add_parser("qualify-stl", help="check an imported case against explicit criteria")
    cad_qualify.add_argument("case", type=Path)
    study_qualify = commands.add_parser("qualify-stl-study", help="apply the same project criteria to every wind case")
    study_qualify.add_argument("study", type=Path)
    study_qualify.add_argument("criteria", type=Path)
    cad_qualify.add_argument("criteria", type=Path, help="project qualification TOML")
    cad_qualify.add_argument("--yplus-surface", type=Path)
    args = parser.parse_args(argv)
    directory = getattr(args, "case", getattr(args, "study", getattr(args, "output", None)))
    try:
        if args.action == "pressure-benchmark":
            if args.export_data:
                shutil.copytree(pressure_benchmark.DATA, args.export_data)
            elif args.baseline_csv:
                sys.stdout.write(pressure_benchmark.prediction_csv(pressure_benchmark.baseline_predictions()))
            else:
                result = pressure_benchmark.evaluate(predictions=args.predictions)
                print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "workspace":
            serve_workspace(args.root, args.port, args.foam_launcher)
            return 0
        if args.action == "app":
            from .desktop import open_app

            open_app(args.root, args.port, args.foam_launcher, browser=args.browser)
            return 0
        if args.action in ("run-transient", "run-stl-transient"):
            case = args.case.resolve()
            plan = TransientPlan(args.time_step_s, args.steps)
            if args.action == "run-transient":
                dfsem = DfsemInlet.read(args.dfsem) if args.dfsem is not None else None
                run_transient(Job.read(args.config), case, plan, args.foam_launcher, dfsem=dfsem)
            else:
                run_stl_transient(case, plan, args.foam_launcher)
            print(f"Transient execution: {case / TRANSIENT_SUMMARY}")
            return 0
        if args.action == "transient-load-window":
            print(json.dumps(load_window(args.case.resolve(), args.start_s, args.end_s), indent=2, allow_nan=False))
            return 0
        if args.action == "export-transient-series":
            export_load_series(args.case.resolve(), args.start_s, args.end_s, sys.stdout)
            return 0
        if args.action == "audit-transient-courant":
            report = courant_report(args.case.resolve(), args.maximum_courant)
            print(json.dumps(report, indent=2, allow_nan=False))
            return 2 if report["limit_met"] is False else 0
        if args.action == "compare-transient-steps":
            report = compare_time_steps(args.coarse.resolve(), args.refined.resolve(), args.start_s, args.end_s)
            print(json.dumps(report, indent=2, allow_nan=False))
            return 0
        if args.action == "benchmark-transient-force":
            case = args.case.resolve()
            if args.save_diagnostics and args.spectrum_segment_samples is None and not args.duration_sweep_s:
                raise ValueError("choose a spectrum or duration check before saving diagnostics")
            report = benchmark_transient_force(case, args.reference, args.metadata,
                                               model_start=args.model_start_s, reference_start=args.reference_start_s,
                                               duration=args.block_duration_s, blocks=args.blocks,
                                               spectrum_segment_samples=args.spectrum_segment_samples,
                                               band_edges_hz=tuple(args.band_edges_hz), duration_sweep_s=tuple(args.duration_sweep_s))
            document = json.dumps(report, indent=2, allow_nan=False)
            if args.save_diagnostics:
                destination = case / FORCE_DIAGNOSTICS_FILE
                with TemporaryDirectory(dir=case, prefix=".force-diagnostics-") as directory:
                    pending = Path(directory) / FORCE_DIAGNOSTICS_FILE
                    pending.write_text(document + "\n", encoding="utf-8")
                    pending.replace(destination)
                print(f"Diagnostics report: {destination}")
            else:
                print(document)
            return 0
        if args.action == "compare":
            comparison = compare_cases(args.baseline.resolve(), args.candidate.resolve())
            print(json.dumps(comparison, indent=2, allow_nan=False))
            return 0
        if args.action == "grid-study":
            study = analyze_grid_study([case.resolve() for case in args.cases])
            print(json.dumps(study, indent=2, allow_nan=False))
            return 0
        if args.action == "sample-pressure":
            print(json.dumps(sample_taps(args.case.resolve(), args.taps), indent=2, allow_nan=False))
            return 0
        if args.action == "benchmark-pressure":
            result = benchmark_taps(args.case.resolve(), args.observations)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "design-wind":
            report = read_wind_design(args.inputs)
            if args.format == "json":
                print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
            else:
                raw = wind_design_csv(report, wall_loads=args.format == "wall-csv", cladding_loads=args.format == "cladding-csv",
                                      roof_loads=args.format == "roof-csv")
                sys.stdout.write(raw.decode("utf-8"))
            return 0
        if args.action == "benchmark-facade-means":
            result = benchmark_facades(
                args.case.resolve(), args.observations, args.source, args.dataset_kind, args.building_frame_rotation_deg,
                inlet_reference=args.inlet_reference, launcher=args.foam_launcher,
            )
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "compare-facade-means":
            reports = []
            for item in args.reports:
                label, separator, path = item.partition("=")
                if not separator or not path:
                    raise ValueError("label each facade report as LABEL=REPORT")
                with Path(path).open("rb") as stream:
                    raw = stream.read(MAX_REPORT_SIZE + 1)
                if len(raw) > MAX_REPORT_SIZE:
                    raise ValueError("facade benchmark report exceeds one MiB")
                try:
                    report = json.loads(raw)
                    if not isinstance(report, dict):
                        raise ValueError("facade benchmark report must be an object")
                    reports.append((label.strip(), report, raw))
                except (UnicodeDecodeError, json.JSONDecodeError) as error:
                    raise ValueError(f"{label} is not readable facade benchmark JSON") from error
            try:
                result = assemble_facade_comparison(reports)
            except (KeyError, TypeError, OverflowError) as error:
                raise ValueError("facade benchmark report is incomplete or invalid") from error
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "inspect-tpu-mat":
            print(json.dumps(inspect_tpu_mat(args.record, args.family), indent=2, allow_nan=False))
            return 0
        if args.action == "pressure-bands":
            result = pressure_bands(args.case.resolve(), args.edges)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "prepare-directions":
            study = prepare_directions(Job.read(args.config), args.study, args.angles)
            print(f"Prepared {len(study['cases'])} cases: {args.study / STUDY_FILE}")
            return 0
        if args.action == "run-directions":
            reports = run_directions(args.study.resolve(), args.foam_launcher)
            passed = sum(report["quality"]["status"] == "screening_checks_passed" for report in reports)
            print(f"Numerical screening passed for {passed}/{len(reports)} directions")
            return 2 if args.require_converged and passed != len(reports) else 0
        if args.action == "direction-envelope":
            result = directional_envelope(args.study.resolve(), args.maximum_angle_gap_deg)
            return print_envelope(result, "samples", args.require_converged)
        if args.action == "pressure-envelope":
            result = pressure_envelope(args.study.resolve(), args.taps, args.maximum_angle_gap_deg)
            return print_envelope(result, "directions", args.require_converged)
        if args.action == "wind-coherence":
            with args.probe_a.open("rb") as a, args.probe_b.open("rb") as b:
                result = analyze_coherence(a.read(WIND_RECORD_LIMIT + 1), b.read(WIND_RECORD_LIMIT + 1), args.source,
                                           args.kind, args.separation_m, args.orientation, args.segment_samples)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "wind-record":
            result = wind_record(args.csv, args.source, args.kind, args.height_m, args.window_s)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "inlet-profile":
            profile = inlet_profile(Job.read(args.config).wind, args.heights)
            print(json.dumps(profile, indent=2, allow_nan=False))
            return 0
        if args.action == "benchmark-inlet":
            profile = benchmark_inlet(Job.read(args.config).wind, args.observations, args.source, args.dataset_kind)
            print(json.dumps(profile, indent=2, allow_nan=False))
            return 0
        if args.action == "fit-inlet-roughness":
            report = fit_inlet_roughness(Job.read(args.config).wind, args.observations,
                                         tuple(args.roughness_bounds_m), tuple(args.fit_heights_m) if args.fit_heights_m else None)
            print(json.dumps(report, indent=2, allow_nan=False))
            return 0
        if args.action == "audit-inlet":
            result = audit_inlet(args.case.resolve(), args.surface)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "audit-inlet-flux":
            result = audit_inlet_flux(args.case.resolve(), args.surface)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "audit-open-boundary-flux":
            result = audit_open_boundary_flux(args.case.resolve())
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "run-abl":
            result = solve_empty_abl(Job.read(args.config), args.case.resolve(), args.foam_launcher, ground_map=args.ground_map)
            print(f"Empty-domain screening: {result['screening_status']}")
            return 2 if args.require_converged and result["screening_status"] != "screening_checks_passed" else 0
        if args.action == "sample-abl":
            result = sample_empty_abl(args.case.resolve(), args.fractions, args.heights, args.foam_launcher)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "audit-abl":
            result = audit_profile_drift(args.case.resolve(), args.probes, args.max_speed_error_percent)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 2 if result["velocity_error_limit_passed"] is False else 0
        if args.action == "compare-abl":
            result = compare_profiles(
                args.baseline_case.resolve(), args.baseline_probes,
                args.candidate_case.resolve(), args.candidate_probes,
                vary_ground_roughness=args.vary_ground_roughness,
            )
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "inspect-stl":
            result = inspect_stl(args.geometry, args.scale_to_metres)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "project-stl":
            result = project_stl(args.geometry, args.scale_to_metres, args.angles)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "check-stl":
            result = check_stl(args.geometry, args.scale_to_metres)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0 if result["outward_nonzero_shells"] else 2
        if args.action == "normalize-stl":
            result = normalize_stl(args.geometry, args.output, args.scale_to_metres)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "normalize-stl-taps":
            result = normalize_stl_taps(args.taps, args.transform, args.output)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "normalize-stl-context":
            result = normalize_stl_context(args.geometry, args.transform, args.output)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "check-stl-native":
            result = check_stl_native(args.geometry, args.foam_launcher, args.log)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0 if result["passed"] else 2
        if args.action == "mesh-stl":
            directory = args.case.resolve()
            prepare_stl_mesh(Job.read(args.config), args.geometry, directory, *stl_mesh_options(args),
                             context=args.context_stl, context_level=args.context_refinement_level)
            run_stl_mesh(directory, args.foam_launcher)
            print(f"STL fluid mesh passed checkMesh: {directory}")
            return 0
        if args.action == "prepare-stl-directions":
            study = prepare_stl_directions(
                Job.read(args.config), args.geometry, args.study, args.angles, *stl_mesh_options(args),
                context=args.context_stl, context_level=args.context_refinement_level,
            )
            print(f"Prepared {len(study['cases'])} imported cases: {args.study / STL_STUDY_FILE}")
            return 0
        if args.action == "run-stl-directions":
            reports = run_stl_directions(args.study.resolve(), args.foam_launcher, angles=args.angles)
            passed = sum(report["quality"]["status"] == "screening_checks_passed" for report in reports)
            print(f"Numerical screening passed for {passed}/{len(reports)} imported directions")
            return 2 if args.require_converged and passed != len(reports) else 0
        if args.action == "status-stl-directions":
            result = stl_direction_status(args.study.resolve())
            print(json.dumps(result, indent=2, allow_nan=False))
            passed = result["screening_pass_count"] == len(result["cases"])
            return 2 if args.require_converged and not passed else 0
        if args.action == "stl-direction-envelope":
            result = stl_direction_envelope(args.study.resolve(), args.maximum_angle_gap_deg)
            return print_envelope(result, "samples", args.require_converged)
        if args.action == "stl-pressure-envelope":
            result = stl_pressure_envelope(args.study.resolve(), args.taps, args.max_distance_m, args.maximum_angle_gap_deg)
            return print_envelope(result, "directions", args.require_converged)
        if args.action == "stl-flow-envelope":
            result = stl_flow_envelope(args.study.resolve(), args.points, args.foam_launcher, args.maximum_angle_gap_deg)
            return print_envelope(result, "directions", args.require_converged)
        if args.action == "stl-section-envelope":
            result = stl_section_envelope(
                args.study.resolve(), args.elevations, tuple(args.reference_xy_m), args.maximum_angle_gap_deg,
            )
            return print_envelope(result, "directions", args.require_converged)
        if args.action == "compare-stl-context-studies":
            result = compare_context_studies(args.baseline_study.resolve(), args.candidate_study.resolve(),
                                             args.maximum_angle_gap_deg)
            return print_envelope(result, "directions", args.require_converged)
        if args.action == "stl-wind-climate":
            result = evaluate_stl_wind_climate(
                args.envelope, args.climate, args.reference_height_m, args.speed_thresholds,
                args.maximum_interpolation_gap_deg,
            )
            print(json.dumps(result, indent=2, allow_nan=False))
            passed = result["screening_pass_count"] == len(result["solved_directions"])
            return 2 if args.require_converged and not passed else 0
        if args.action == "qualify-stl-wind-climate":
            result = qualify_stl_wind_climate(args.report, args.criteria)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0 if result["passed"] else 2
        if args.action == "report-stl-mesh":
            result = stl_mesh_report(args.case.resolve())
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "compare-stl-mesh":
            result = compare_stl_meshes(args.baseline.resolve(), args.candidate.resolve())
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "stl-grid-study":
            result = stl_grid_study([case.resolve() for case in args.cases])
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "stl-pressure-grid-study":
            result = stl_pressure_grid([case.resolve() for case in args.cases], args.taps, args.max_distance_m)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "run-stl":
            directory = args.case.resolve()
            result = solve_stl(directory, args.foam_launcher)
            status = result["quality"]["status"]
            print(f"Imported mesh screening: {status}; summary at {directory / 'stl-summary.json'}")
            return 2 if args.require_converged and status != "screening_checks_passed" else 0
        if args.action == "audit-stl-pressure":
            result = audit_stl_pressure(args.case.resolve(), args.patch)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0 if result["matches_openfoam_loads"] else 2
        if args.action == "sample-stl-pressure":
            result = sample_stl_taps(args.case.resolve(), args.taps, args.max_distance_m)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "benchmark-stl-tap-bands":
            report = benchmark_tap_bands(
                args.case.resolve(), args.observations, rotation=args.building_frame_rotation_deg,
                max_distance_m=args.max_distance_m, source=args.source,
                inlet_reference=args.pressure_reference == "inlet-centerline", launcher=args.foam_launcher,
            )
            print(json.dumps(report, indent=2, allow_nan=False))
            return 0
        if args.action == "sample-stl-flow":
            result = sample_stl_flow(args.case.resolve(), args.points, args.foam_launcher)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "benchmark-stl-flow":
            result = benchmark_stl_flow(args.case.resolve(), args.probes, args.observations, args.source, args.dataset_kind)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "benchmark-stl-flow-grid":
            runs = [(case.resolve(), probes_path) for case, probes_path in args.run]
            result = benchmark_stl_flow_grid(runs, args.observations, args.source, args.dataset_kind)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "benchmark-stl-pressure":
            result = benchmark_stl_taps(
                args.case.resolve(), args.observations, args.max_distance_m, args.maximum_rmse_cp,
                metadata=args.metadata,
            )
            print(json.dumps(result, indent=2, allow_nan=False))
            return 2 if result["rmse_limit_met"] is False else 0
        if args.action == "report-stl":
            directory = args.case.resolve()
            result = summarize_stl(directory)
            status = result["quality"]["status"]
            print(f"Imported mesh screening: {status}; summary at {directory / 'stl-summary.json'}")
            return 2 if args.require_converged and status != "screening_checks_passed" else 0
        if args.action == "archive-stl-case":
            directory = args.output
            result = archive_stl_case(args.case, args.output)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "verify-stl-archive":
            print(json.dumps(verify_stl_archive(args.archive), indent=2, allow_nan=False))
            return 0
        if args.action == "audit-stl-blockage":
            result = stl_blockage(args.case.resolve(), args.maximum_blockage_percent, scope=args.blockage_scope)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 2 if result["blockage_limit_met"] is False else 0
        if args.action == "stl-pressure-bands":
            result = stl_bands(args.case.resolve(), args.edges)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "stl-section-loads":
            result = stl_section_loads(args.case.resolve(), args.elevations, tuple(args.reference_xy_m))
            print(json.dumps(result, indent=2, allow_nan=False))
            return 2 if args.require_converged and result["screening_status"] != "screening_checks_passed" else 0
        if args.action == "stl-story-loads":
            result = transfer_story_loads(args.case.resolve(), args.schedule)
            print(json.dumps(result, indent=2, allow_nan=False))
            screened = result["screening_status"] == "screening_checks_passed"
            return 2 if not result["conservation"]["matches_pressure_audit"] or (args.require_converged and not screened) else 0
        if args.action == "compare-building-responses":
            from .drift_check import with_drift_check
            from .response_comparison import read_comparison

            options = {k: getattr(args, k) for k in ("axis", "quantity", "story") if getattr(args, k) is not None}
            if options and args.format != "html":
                raise ValueError("Chart selections require --format html.")
            if args.require_candidate_within_limit and args.drift_limit_pct is None:
                raise ValueError("--require-candidate-within-limit requires --drift-limit-pct.")
            raw = args.baseline.read_bytes(), args.candidate.read_bytes()
            comparison, records = read_comparison(*raw)
            comparison = with_drift_check(comparison, args.drift_limit_pct)
            if args.format == "html":
                from .comparison_report import comparison_report

                sys.stdout.buffer.write(comparison_report(comparison, records, raw, options).encode("utf-8"))
            else:
                print(json.dumps(comparison, indent=2, allow_nan=False))
            if not comparison["comparable"]:
                return 2
            if args.require_candidate_within_limit and comparison["drift_check"]["models"]["candidate"]["exceeded_count"]:
                return 2
            return 0
        if args.action == "verify-building-response":
            from .building_response import response_csv, verify_response
            from .workspace_example import EXAMPLE_SCHEDULE, TOWER

            if args.case is not None and not all((args.loads, args.schedule, args.model)):
                raise ValueError("For a project case, supply --loads, --schedule and --model")
            try:
                report = verify_response(
                    args.case or TOWER,
                    (args.loads or TOWER / "story-loads.csv").read_bytes(),
                    (args.schedule or EXAMPLE_SCHEDULE).read_bytes(),
                    (args.model or TOWER / "response-model.json").read_bytes(),
                    args.load_case,
                )
            except (KeyError, TypeError, IndexError) as error:
                raise ValueError(f"incomplete structural response input ({error})") from error
            if args.format == "json":
                print(json.dumps(report, allow_nan=False, separators=(",", ":")))
            else:
                sys.stdout.write(response_csv(report))
            return 0 if report["verified"] else 2
        if args.action == "analyze-frame":
            from .frame_analysis import analyze_frame, frame_history_csv, member_csv
            from .wind_combinations import combination_csv
            from .workspace_example import FRAME_LOADS, FRAME_MODEL, FRAME_SCHEDULE, TOWER

            if args.case is not None and not all((args.loads, args.schedule, args.model)):
                raise ValueError("For a project case, supply --loads, --schedule and --model")
            if args.require_within_limit and args.drift_limit_pct is None:
                raise ValueError("--require-within-limit requires --drift-limit-pct.")
            try:
                report = analyze_frame(
                    args.case or TOWER, (args.loads or FRAME_LOADS).read_bytes(), (args.schedule or FRAME_SCHEDULE).read_bytes(),
                    (args.model or FRAME_MODEL).read_bytes(), args.load_case, args.drift_limit_pct,
                    wind_combination_choice(args), beam_material_choice(args), column_bar_choice(args), bar_size_choice(args),
                )
            except (KeyError, TypeError, IndexError) as error:
                raise ValueError(f"incomplete frame analysis input ({error})") from error
            if args.format == "json":
                print(json.dumps(report, allow_nan=False, separators=(",", ":")))
            elif args.format == "combinations-csv":
                sys.stdout.write(combination_csv(report))
            elif args.format == "beams-csv":
                from .rc_beams import KEY as BEAMS_KEY, design_csv as beam_design_csv

                sys.stdout.write(beam_design_csv(report["members"]["beams"], report[BEAMS_KEY]))
            elif args.format == "columns-csv":
                from .rc_columns import KEY as COLUMNS_KEY, design_csv as column_design_csv

                sys.stdout.write(column_design_csv(report["members"]["columns"], report[COLUMNS_KEY]))
            elif args.format == "joints-csv":
                from .rc_joints import KEY as JOINTS_KEY, design_csv as joint_design_csv

                sys.stdout.write(joint_design_csv(report["members"]["columns"], report[JOINTS_KEY]))
            elif args.format == "drawings-dxf":
                sys.stdout.write(drawing_file(report))
            elif args.format == "beam-cutoffs-csv":
                from . import rc_bars, rc_cutoffs

                sys.stdout.write(rc_cutoffs.cutoff_csv(report["members"]["beams"], report[rc_bars.KEY]))
            elif args.format in ("beam-bars-csv", "column-bars-csv"):
                from . import rc_bars, rc_beams, rc_columns

                kind, key, table = (("beams", rc_beams.KEY, rc_bars.beam_csv) if args.format == "beam-bars-csv" else
                                    ("columns", rc_columns.KEY, rc_bars.column_csv))
                sys.stdout.write(table(report["members"][kind], report[key], report[rc_bars.KEY]))
            else:
                sys.stdout.write(frame_history_csv(report) if args.format == "history-csv" else member_csv(report))
            if args.require_within_limit and report["drift_check"]["exceeded_count"]:
                return 2
            return 0 if report["verified"] else 2
        if args.action == "analyze-ground-motion-suite":
            from .load_combinations import combination_csv
            from .member_forces import suite_member_csv
            from .record_suite import analyze_suite, story_csv
            from .seismic_design import (KEY as DESIGN_KEY, beam_bar_csv, beam_csv as seismic_beam_csv, column_bar_csv, column_csv,
                                         cutoff_csv, design_csv, joint_csv)
            from .workspace_example import SEISMIC_MODEL, SUITE_RECORDS

            if args.require_within_limit and args.drift_limit_pct is None:
                raise ValueError("--require-within-limit requires --drift-limit-pct.")
            try:
                summary = analyze_suite((args.model or SEISMIC_MODEL).read_bytes(),
                                        chosen_suite(args, SUITE_RECORDS), args.drift_limit_pct, design_target(args),
                                        args.scaling.replace("-", "_"), report_writer(args.reports_dir),
                                        args.exchange_components, design_choice(args), gravity_choice(args),
                                        beam_material_choice(args, True), column_bar_choice(args), bar_size_choice(args))
            except (KeyError, TypeError, IndexError) as error:
                raise ValueError(f"incomplete record suite input ({error})") from error
            if args.format == "json":
                print(json.dumps(summary, allow_nan=False, separators=(",", ":")))
            else:
                sys.stdout.write({"story-csv": story_csv, "design-csv": design_csv,
                                  "members-csv": lambda value: suite_member_csv(value, value[DESIGN_KEY]),
                                  "combinations-csv": lambda value: combination_csv(value, value[DESIGN_KEY]),
                                  "beams-csv": seismic_beam_csv, "columns-csv": column_csv, "joints-csv": joint_csv,
                                  "beam-bars-csv": beam_bar_csv, "column-bars-csv": column_bar_csv,
                                  "beam-cutoffs-csv": cutoff_csv, "drawings-dxf": drawing_file}[args.format](summary))
            if args.require_within_limit and summary["drift_check"]["exceeded_count"]:
                return 2
            return 0 if summary["verified"] else 2
        if args.action == "analyze-response-spectrum":
            from .load_combinations import combination_csv
            from .member_forces import member_csv
            from .seismic_design import (KEY as DESIGN_KEY, beam_bar_csv, beam_csv as seismic_beam_csv, column_bar_csv, column_csv,
                                         cutoff_csv, design_csv, joint_csv)
            from .spectrum_analysis import analyze_response_spectrum, modes_csv, story_csv
            from .workspace_example import SEISMIC_MODEL, SPECTRUM

            if args.require_within_limit and args.drift_limit_pct is None:
                raise ValueError("--require-within-limit requires --drift-limit-pct.")
            try:
                report = analyze_response_spectrum((args.model or SEISMIC_MODEL).read_bytes(), spectrum_choice(args, SPECTRUM),
                                                   args.combination, args.drift_limit_pct, design_choice(args),
                                                   gravity_choice(args), beam_material_choice(args, True), column_bar_choice(args),
                                                   bar_size_choice(args))
            except (KeyError, TypeError, IndexError) as error:
                raise ValueError(f"incomplete response spectrum input ({error})") from error
            if args.format == "json":
                print(json.dumps(report, allow_nan=False, separators=(",", ":")))
            else:
                sys.stdout.write({"story-csv": story_csv, "modes-csv": modes_csv, "design-csv": design_csv,
                                  "members-csv": lambda value: member_csv(value, value[DESIGN_KEY]),
                                  "combinations-csv": lambda value: combination_csv(value, value[DESIGN_KEY]),
                                  "beams-csv": seismic_beam_csv, "columns-csv": column_csv, "joints-csv": joint_csv,
                                  "beam-bars-csv": beam_bar_csv, "column-bars-csv": column_bar_csv,
                                  "beam-cutoffs-csv": cutoff_csv, "drawings-dxf": drawing_file}[args.format](report))
            if args.require_within_limit and report["drift_check"]["exceeded_count"]:
                return 2
            return 0 if report["verified"] else 2
        if args.action == "floor-weight":
            from .floor_weight import KEY, masses_kg, read_build_up
            from .time_history import PERMANENT_KEY, read_building

            model = json.loads(args.model.read_bytes())
            build_up = read_build_up({"frame": args.frame, "slab_mm": args.slab_mm, "finishes_kn_m2": args.finishes,
                                      "roof_finishes_kn_m2": args.finishes if args.roof_finishes is None else args.roof_finishes,
                                      "partitions_kn_m2": args.partitions, "facade_kn_m2": args.facade})
            weighed = {key: value for key, value in model.items() if key != PERMANENT_KEY}
            weighed.update({"story_mass_kg": masses_kg(model, build_up), KEY: build_up})
            text = json.dumps(weighed, indent=2, allow_nan=False)
            read_building(text.encode())
            print(text)
            return 0
        if args.action == "design-spectrum":
            from .site_spectrum import site_spectrum

            print(json.dumps(site_spectrum(site_choice(args)), indent=2, allow_nan=False))
            return 0
        if args.action in ("analyze-ground-motion", "analyze-gust"):
            from .member_forces import history_member_csv
            from .time_history import analyze_ground_motion, analyze_gust, history_csv
            from .workspace_example import FRAME_LOADS, FRAME_MODEL, FRAME_SCHEDULE, GUST_RECORD, SEISMIC_MODEL, SEISMIC_RECORDS, TOWER

            if args.require_within_limit and args.drift_limit_pct is None:
                raise ValueError("--require-within-limit requires --drift-limit-pct.")
            try:
                if args.action == "analyze-ground-motion":
                    chosen = {"x": args.record_x, "y": args.record_y}
                    if args.model is None and not any(chosen.values()):
                        chosen = SEISMIC_RECORDS
                    elif args.model is None or not any(chosen.values()):
                        raise ValueError("Supply --model together with --record-x, --record-y or both")
                    report = analyze_ground_motion((args.model or SEISMIC_MODEL).read_bytes(),
                                                   {axis: path.read_bytes() for axis, path in chosen.items() if path},
                                                   args.drift_limit_pct, design_target(args))
                else:
                    if args.case is not None and not all((args.loads, args.schedule, args.model)):
                        raise ValueError("For a project case, supply --loads, --schedule and --model")
                    report = analyze_gust(
                        args.case or TOWER, (args.loads or FRAME_LOADS).read_bytes(), (args.schedule or FRAME_SCHEDULE).read_bytes(),
                        (args.model or FRAME_MODEL).read_bytes(), (args.wind or GUST_RECORD).read_bytes(), args.load_case,
                        args.drift_limit_pct)
            except (KeyError, TypeError, IndexError) as error:
                raise ValueError(f"incomplete time history input ({error})") from error
            if args.format == "json":
                print(json.dumps(report, allow_nan=False, separators=(",", ":")))
            else:
                sys.stdout.write(history_member_csv(report) if args.format == "members-csv" else history_csv(report))
            if args.require_within_limit and report["drift_check"]["exceeded_count"]:
                return 2
            return 0 if report["verified"] else 2
        if args.action == "verify-story-import":
            from .structural_import import verify_story_import

            try:
                result = verify_story_import(args.case.resolve(), args.loads.read_bytes(), args.schedule.read_bytes(), args.load_case)
            except (KeyError, TypeError, IndexError) as error:
                raise ValueError(f"incomplete structural verification input ({error})") from error
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0 if result["verified"] else 2
        if args.action == "export-stl-story-loads":
            directory = args.output
            result = export_story_load_cases(args.study.resolve(), args.schedule, args.output, args.require_converged)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "compare-stl-context-stories":
            result = compare_context_story_loads(args.baseline.resolve(), args.candidate.resolve(), args.schedule)
            print(json.dumps(result, indent=2, allow_nan=False))
            conserved = result["conservation"]["matches_pressure_audit"]
            return 2 if not conserved or (args.require_converged and not result["both_screening_passed"]) else 0
        if args.action == "copy-stl-mesh":
            profile = (tuple((height, speed) for height, speed, _ in read_inlet_observations(args.inlet_velocity_profile.read_bytes()))
                       if args.inlet_velocity_profile else None)
            result = copy_stl_mesh(
                args.source.resolve(), args.case.resolve(), iterations=args.iterations, ranks=args.ranks,
                turbulence_model=args.turbulence_model, inlet_roughness_length_m=args.inlet_roughness_length_m,
                ground_roughness_length_m=args.ground_roughness_length_m,
                turbulence_advection=args.turbulence_advection, inlet_velocity_profile=profile,
            )
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "stl-coefficients":
            result = stl_coefficients(args.case.resolve(), args.reference_area_m2, args.reference_length_m)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "compare-stl":
            result = compare_stl_solves(args.baseline.resolve(), args.candidate.resolve(),
                                        context_experiment=args.context_experiment)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 2 if args.require_converged and not result["both_screening_passed"] else 0
        if args.action == "compare-stl-context-pressure":
            result = compare_context_pressure(args.baseline.resolve(), args.candidate.resolve(), args.taps,
                                              args.max_distance_m)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 2 if args.require_converged and not result["both_screening_passed"] else 0
        if args.action == "compare-stl-context-flow":
            result = compare_context_flow(args.baseline.resolve(), args.baseline_probes,
                                          args.candidate.resolve(), args.candidate_probes)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 2 if args.require_converged and not result["both_screening_passed"] else 0
        if args.action == "audit-stl-yplus":
            result = audit_stl_yplus(
                args.case.resolve(), args.minimum_y_plus, args.maximum_y_plus, args.surface,
            )
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        if args.action == "qualify-stl":
            result = qualify_stl(args.case.resolve(), args.criteria, args.yplus_surface)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0 if result["passed"] else 2
        if args.action == "qualify-stl-study":
            result = qualify_stl_study(args.study.resolve(), args.criteria)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0 if result["passed"] else 2
        directory = directory.resolve()
        if args.action == "report":
            report = summarize(Job.read_case(directory), directory)
        elif args.action == "run-prepared":
            report = solve_prepared_box(directory, args.foam_launcher)
        else:
            job = Job.read(args.config)
            cells = prepare_case(job, directory)
            print(f"Case: {directory} ({cells:,} cells)", flush=True)
            if args.action == "prepare":
                return 0

            report = solve_prepared_box(directory, args.foam_launcher, cells)
        status = report["quality"]["status"]
        print(f"Results: {directory / 'summary.json'}")
        print(f"Facade pressures: {directory / 'facade_pressure.csv'}")
        print(f"Numerical screening: {status}")
        return 2 if args.require_converged and status != "screening_checks_passed" else 0
    except FileExistsError:
        print(f"windforma: path already exists: {directory}", file=sys.stderr)
    except subprocess.CalledProcessError as error:
        print(f"windforma: OpenFOAM failed (status {error.returncode}); see {directory}/log.*",
              file=sys.stderr)
    except (OSError, ValueError, OverflowError, ParseError, csv.Error) as error:
        print(f"windforma: {error}", file=sys.stderr)
    return 1
