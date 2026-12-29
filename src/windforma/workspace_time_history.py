"""Collect a building and a ground motion or wind record, run the time history outside the server and present it."""

from errno import EEXIST, ENOTEMPTY
from functools import cache
from hashlib import sha256
from html import escape
import json
from math import isfinite
from pathlib import Path
import re
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread, Timer
from urllib.parse import urlencode

from . import cracked_sections, workspace_bar_layout, workspace_beam_design, workspace_column_design, workspace_floor_weight, workspace_snow
from .analysis_progress import GUST_STAGES, PROGRESS, ground_stages, suite_stages
from .building_checks import check_sizes
from .floor_weight import (CONCRETE_KN_M3, FRAME as FLOOR_FRAME, INPUTS as FLOOR_INPUTS, KEY as BUILD_UP_KEY, STEEL_KN_M3, TYPICAL,
                           masses_kg, read_build_up)
from .frame_analysis import MAX_LINES, element_count
from .load_combinations import STORAGE_MASS_SHARE
from .progress import PREFIX, VARIABLE
from .rc_sections import CONCRETE_RANGE_MPA, elastic_modulus_mpa
from .record_suite import EACH_RECORD, KIND as SUITE_KIND, MOST, NAME_LENGTH, SUITE_MEAN
from .seismic_design import CLASSES, CONCRETE_SYSTEMS, FEWEST_RECORDS, KEY as DESIGN_KEY, RECORDED_LEVEL, SYSTEMS
from .site_spectrum import STIFF_DEEP, UNCLEAR_DEPTH, ZONE_FACTORS_G, site_spectrum
from .time_history import GRAVITY_KEY, GRAVITY_M_S2, KIND, MAX_BYTES, MAX_LEVELS, PERMANENT_KEY
from .workspace_example import GUST_RECORD, SEISMIC_RECORDS, SUITE_RECORDS
from .workspace_frame import TRANSFER_CHECKS, bar, drift_banner, engines, frame_stage, mode_table, peak, read_saved_file
from .workspace_members import KEY as MEMBERS_KEY, MEMBER_FILE, history_section
from .workspace_runs import analysis_sheet
from .workspace_seismic_design import site_section
from .workspace_shell import icon, report_actions, report_sheet
from .workspace_static import static_url


STORE = "time-history-analyses"
GUST_STORE = "gust-histories"
SUITE_STORE = "time-history-suites"
RECORD = "time-history.json"
SUITE_RECORD = "suite.json"
SUITE_STORIES = "story-response.csv"
REPORTS = "reports"
MODEL = "building.json"
HISTORY = "floor-history.csv"
WIND = "wind-speed.csv"
GROUND = {"x": "ground-motion-x.txt", "y": "ground-motion-y.txt"}
UPLOAD_LIMIT = MAX_BYTES
SUITE_UPLOAD_LIMIT = 4 * MAX_BYTES
WORKSPACE_ELEMENTS = 1500
TIME_LIMIT_S = 420
SUITE_TIME_LIMIT_S = 3600
LISTED = 12
BUILDING = (
    ("stories", "Number of stories", "10", "whole"),
    ("story_height", "Story height (m)", "4", "number"),
    ("first_story_height", "First story height (m, optional)", "", "optional"),
)
FLOORS = (
    ("slab_mm", "Slab thickness (mm)", f"{TYPICAL['slab_mm']:g}", "optional"),
    ("finishes_kn_m2", "Finishes, ceiling and services (kN/m²)", f"{TYPICAL['finishes_kn_m2']:g}", "optional"),
    ("roof_finishes_kn_m2", "The same on the roof (kN/m²)", f"{TYPICAL['roof_finishes_kn_m2']:g}", "optional"),
    ("partitions_kn_m2", "Partition walls (kN/m² of floor)", f"{TYPICAL['partitions_kn_m2']:g}", "optional"),
    ("facade_kn_m2", "Outer walls (kN/m² of wall)", f"{TYPICAL['facade_kn_m2']:g}", "optional"),
    ("floor_mass", "Mass of each floor (t, optional)", "", "optional"),
    ("roof_mass", "Mass of the roof (t, optional)", "", "optional"),
)
FRAME = (
    ("bays_x", "Bays along X", "2", "whole"),
    ("bay_x", "Bay width along X (m)", "6", "number"),
    ("bays_y", "Bays along Y", "2", "whole"),
    ("bay_y", "Bay width along Y (m)", "6.5", "number"),
    ("column_width", "Column width along X (m)", "0.7", "number"),
    ("column_depth", "Column depth along Y (m)", "0.7", "number"),
    ("beam_width", "Beam width (m)", "0.4", "number"),
    ("beam_depth", "Beam depth (m)", "0.7", "number"),
    ("youngs_modulus", "Young’s modulus (GPa, optional)", "", "optional"),
)
MOTION = (
    ("scale_x", "Scale factor along X", "1", "optional"),
    ("scale_y", "Scale factor along Y", "1", "optional"),
)
DESIGN = (
    ("design_sds", "Short-period design acceleration SDS (g)", "", "optional"),
    ("design_sd1", "Design acceleration at 1 s, SD1 (g)", "", "optional"),
    ("design_long_period", "Long-period transition TL (s)", "", "optional"),
    ("scaling_lower", "Range start (× building period)", "0.2", "optional"),
    ("scaling_upper", "Range end (× building period)", "1.5", "optional"),
    ("scaling_level", "Required level (% of design spectrum, optional)", "", "optional"),
)
GRAVITY = (("include", "Include"), ("omit", "Leave out"))
SPECTRUM_SOURCE = "spectrum"
CONCRETE_GPA, STEEL_GPA = 30.0, 205.0
SOURCES = (("sample", "Built-in sample"), ("suite", "Built-in suite of seven records"), ("upload", "My own records"),
           (SPECTRUM_SOURCE, "No record: design spectrum only"))
SUITE_SCALING = ((SUITE_MEAN, "The average of the suite"), (EACH_RECORD, "Each record on its own"))
ORIENTATIONS = (("supplied", "As supplied"), ("both", "Also with X and Y exchanged"))
SYSTEM_CHOICES = (("", "No design values"), *(
    (key, f'{row["name"]} · R {row["response_modification"]:g} · Cd {row["deflection_amplification"]:g}')
    for key, row in SYSTEMS.items()))
IMPORTANCE_TEXT = {"special": "Importance (special)", "i": "Importance (1)", "ii": "Importance (2) or (3)"}
CLASS_CHOICES = (("", "Choose the importance"), *(
    (key, f'{IMPORTANCE_TEXT[key]} · class {row["name"]} · IE {row["importance_factor"]:g} · allowable drift {row["allowable_drift_ratio"] * 100:g} %')
    for key, row in CLASSES.items()))
SITE_ZONES = (("", "Enter SDS, SD1 and TL myself"), ("1", "Seismic zone I · most of Korea"),
              ("2", "Seismic zone II · northern Gangwon and Jeju"))
SITE_CLASSES = (("", "Choose a site class"), ("s1", "S1 · rock"), ("s2", "S2 · shallow, stiff soil"),
                ("s3", "S3 · shallow, soft soil"), ("s4", "S4 · deep, stiff soil"),
                ("s4-stiff", "S4 · deep soil, 360 m/s or more"), ("s5", "S5 · deep, soft soil"),
                ("s5-unclear", "S5 · bedrock depth unclear"))
SITE_VARIANTS = {"s4-stiff": ("s4", STIFF_DEEP), "s5-unclear": ("s5", UNCLEAR_DEPTH)}
SITE_FIELDS = ("site_zone", "site_class", "site_map")
SNOW_IMPORTANCE = {"special": "special", "i": "1", "ii": "2"}
ROOF_AND_STORAGE = ("storage", "roof_in_use")
FIELD_NAMES = tuple(key for key, *_ in (*BUILDING, *FLOORS, *FRAME, *MOTION, *DESIGN)) + SITE_FIELDS + (
    "motion", "orientation", "suite_scaling", "design_system", "seismic_class", "damping", "gravity", "gravity_factor", "drift_limit",
    "live_load", "roof_live_load", "parking_or_assembly", *ROOF_AND_STORAGE, *workspace_snow.NAMES, *workspace_beam_design.NAMES, *workspace_column_design.NAMES,
    *workspace_bar_layout.NAMES)
ROOF_AND_STORAGE_OPTIONS = dict(zip(ROOF_AND_STORAGE, ("--storage", "--roof-in-use"), strict=True))
FLOOR_WEIGHT_FIELDS = (*(key for key, *_ in (*BUILDING, *FLOORS, *FRAME)), "design_system")
DESIGN_REQUIRED = ("design_sds", "design_sd1", "design_long_period")
RECORDS_ONLY = ("scaling_lower", "scaling_upper", "scaling_level", "damping")
UPLOADS = ("record_x", "record_y")
CHECKS = (
    ("support_equilibrium", "Support reactions", "Reactions balance a reference lateral load."),
    ("story_shear_equilibrium", "Story shear", "Column shears in every story equal the load above."),
    ("diaphragm_kinematics", "Rigid floors", "Every column top follows its floor."),
    ("flexibility_reciprocity", "Reciprocity", "The floor flexibility matrix is symmetric."),
    ("modal_frequencies", "Vibration modes", "OpenSees frequencies match the condensed floor model."),
    ("p_delta_stiffness", "Gravity (P-Δ)",
     "OpenSees under gravity gives the sway and column shear of an independent geometric stiffness of the story weights."),
    ("newmark_solution", "Solver agreement", "OpenSees matches an independent Newmark solution at every step."),
    ("time_step_accuracy", "Time step accuracy", "Peak displacements and drifts match the exact solution for this record."),
    ("member_equilibrium", "Member forces",
     "For every vibration shape of the floors, the columns of each story balance the floor forces above, in shear, torsion "
     "and overturning."),
    ("member_envelope", "Member force peaks",
     "The largest force of every column and beam end, rebuilt from the floor motion, equals the envelope OpenSees records "
     "in that member during the run."),
    ("cracked_time_step", "Cracked frame",
     "Two independent time integrations of the frame with cracked sections agree on every peak sway and drift."),
)
CRACKED_NOTE = "Only the design values of story drift and sway stability come from a second model with cracked sections. "
SCALING_CHECK = ("spectrum_scaling", "Spectrum scaling",
                 "An independent Newmark oscillator confirms the scaled record reaches the required level at the controlling period.")


def history_url(key=None, **options):
    query = {} if key is None else {"result": key}
    return "/time-history" + ("?" + urlencode({**query, **options}) if query or options else "")


def suite_url(key, **options):
    return "/time-history?" + urlencode({"suite": key, **options})


def gust_url(name, frame, key, **options):
    return "/gust-history?" + urlencode({"name": name, "result": frame, "gust": key, **options})


def field(values, key, label, default, kind):
    attributes = 'type="number" step="1" min="1"' if kind == "whole" else 'type="number" step="any"'
    required = "" if kind == "optional" else " required"
    shown = " data-for-records" if key in RECORDS_ONLY else ""
    return f'<label{shown}>{escape(label)}<input name="{key}" {attributes}{required} value="{escape(values.get(key, default))}"></label>'


def check_box(values, key, label):
    marked = " checked" if values.get(key) == "yes" else ""
    return f'<label class="check-row"><input type="checkbox" name="{key}" value="yes"{marked}>{label}</label>'


def setup_form(token, values=None, error=""):
    values = values or {}
    note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    fields = {name: "".join(field(values, *row) for row in rows) for name, rows in (("building", BUILDING), ("floors", FLOORS), ("frame", FRAME),
                                                                                    ("motion", MOTION), ("design", DESIGN))}
    chosen = values.get("motion", "sample")
    scaling = (" open" if chosen == SPECTRUM_SOURCE or any(values.get(key, "").strip() for key in (*DESIGN_REQUIRED, "site_zone"))
               else "")
    zone, ground = values.get("site_zone", ""), values.get("site_class", "")
    zones = "".join(f'<option value="{value}"{" selected" if zone == value else ""}>{label}</option>' for value, label in SITE_ZONES)
    grounds = "".join(f'<option value="{value}"{" selected" if ground == value else ""}>{label}</option>'
                      for value, label in SITE_CLASSES)
    options = "".join(f'<option value="{value}"{" selected" if chosen == value else ""}>{label}</option>' for value, label in SOURCES)
    turned = values.get("orientation", ORIENTATIONS[0][0])
    turns = "".join(f'<option value="{value}"{" selected" if turned == value else ""}>{label}</option>' for value, label in ORIENTATIONS)
    together = values.get("suite_scaling", SUITE_MEAN)
    modes = "".join(f'<option value="{value}"{" selected" if together == value else ""}>{label}</option>'
                    for value, label in SUITE_SCALING)
    weight = values.get("gravity", GRAVITY[0][0])
    gravity = "".join(f'<option value="{value}"{" selected" if weight == value else ""}>{label}</option>' for value, label in GRAVITY)
    system, grade = values.get("design_system", ""), values.get("seismic_class", "")
    systems = "".join(f'<option value="{value}"{" selected" if system == value else ""}>{escape(label)}</option>'
                      for value, label in SYSTEM_CHOICES)
    grades = "".join(f'<option value="{value}"{" selected" if grade == value else ""}>{escape(label)}</option>'
                     for value, label in CLASS_CHOICES)
    designing = " open" if system or grade else ""
    beams = "".join(field(values, key, label, default, "optional")
                    for key, label, default, _ in (*workspace_beam_design.FIELDS, *workspace_column_design.FIELDS)) + workspace_bar_layout.fields(values)
    return f'''<form method="post" action="/time-history" enctype="multipart/form-data" class="panel setup" id="time-history-setup"
      data-source="{escape(chosen)}" data-busy="Running OpenSees…" data-analysis-progress="/analysis-progress"><input type="hidden" name="progress">
    <h2>Set up an earthquake time history</h2>
    <p>Five short steps. The defaults describe a ten-story concrete frame, so you can run it as it is and change one
    value at a time.</p>
    {note}<input type="hidden" name="token" value="{escape(token)}">
    <fieldset><legend>1 · Building</legend>
      <p class="path">Leave the height of the first story empty when it is the same as the others.</p>
      <div class="setup-fields">{fields["building"]}</div></fieldset>
    <fieldset><legend>2 · Frame</legend>
      <p class="path">Columns stand at every grid crossing and beams join neighbouring columns at each floor. X and Y are
      the two plan directions. Leave Young’s modulus empty: Windforma then takes the value of KDS 14 20 10 for the concrete
      strength you enter below, 30 GPa when you enter none, and 205 GPa for a steel system.</p>
      <div class="setup-fields">{fields["frame"]}</div></fieldset>
    <fieldset><legend>3 · Weight of the floors</legend>
      <p class="path">The weight decides how hard an earthquake pushes the building and what the columns carry. Say what the floors are
      made of; Windforma adds the beams and the columns from their sizes, concrete at {CONCRETE_KN_M3:g} kN/m³ and steel at {STEEL_KN_M3:g} kN/m³. Screed, tiles, ceiling and
      ducts come to about 1 to 2 kN/m², light partition walls to 1 kN/m². Leave the live load out: people and goods are entered further
      down, and where the code counts a part of stored goods or heavy snow as mass, Windforma adds it. If you know the mass of a whole
      floor with its beams and columns, enter it instead: it then replaces the entries above. The mass of a floor also counts for the
      roof unless you enter one for the roof.</p>
      <div class="setup-fields" data-floor-weight="/floor-weight.json">{fields["floors"]}</div>
      <p class="path site-result" data-floor-result role="status"></p></fieldset>
    <fieldset><legend>4 · Ground motion</legend>
      <p class="path">Use the built-in sample (synthetic, 0.25 g along X and 0.18 g along Y) to learn the workflow, or
      upload recorded accelerations: a PEER NGA <code>.AT2</code> file, or a CSV with <code>time_s</code> and
      <code>acceleration_g</code> (or <code>acceleration_m_s2</code>) columns. A scale factor multiplies the record;
      clear it to leave that direction out.</p>
      <p class="path">Design codes ask for several records, because every earthquake shakes a building differently.
      Choose the built-in suite, or select two to {MOST} files in each box, to run them all in one go: with seven or more
      records the design value is the mean of their peak responses, with fewer it is the largest. Files along X and Y are
      paired in alphabetical order of their names, so name the two directions of a record alike.</p>
      <p class="path">An earthquake does not know which way a building faces. KDS 41 17 00 therefore asks for every record
      of a suite to be run a second time with its X and Y files exchanged. Choose that under <strong>Directions of each
      record</strong>: each record then counts with the larger of its two peaks, and the run takes twice as long.</p>
      <p class="path">No record at hand? Choose <strong>No record: design spectrum only</strong>. Windforma then runs a
      response spectrum analysis: it reads from the design spectrum how hard an earthquake pushes each vibration mode of
      the frame and combines the peaks of all modes. It needs only the design spectrum (SDS, SD1 and TL, or for a
      site in Korea the seismic zone and the site class), takes under a second, and gives peak values in place of
      histories. The scale factors then multiply the spectrum; leave them at 1.</p>
      <div class="setup-fields"><div class="setup-field"><label for="motion-source">Record source</label>
          <select id="motion-source" name="motion">{options}</select></div>
        <label data-for-records>Records along X<input type="file" name="record_x" multiple accept=".at2,.AT2,.csv,.txt,text/csv,text/plain"></label>
        <label data-for-records>Records along Y (optional)<input type="file" name="record_y" multiple accept=".at2,.AT2,.csv,.txt,text/csv,text/plain"></label>
        {fields["motion"]}
        <div class="setup-field" data-for-records><label for="record-orientation">Directions of each record</label>
          <select id="record-orientation" name="orientation">{turns}</select></div></div>
      <details{scaling} data-design-spectrum><summary><span data-for-records>Scale to a design spectrum (optional)</span><span
        data-for-spectrum>Design spectrum of the analysis</span></summary>
        <p class="path" data-for-spectrum>A design spectrum states how strongly the ground at your site can shake
        buildings of each natural period. Enter its three values from your design code or site hazard report:
        S<sub>DS</sub> is the plateau for short periods, S<sub>D1</sub> the value at a period of one second, and
        T<sub>L</sub> the period beyond which the spectrum falls faster; KDS 41 17 00 fixes T<sub>L</sub> at 5 s. The
        spectrum belongs to 5 % damping, so the analysis uses 5 % for every mode.</p>
        <p class="path" data-for-records>A design spectrum states how strongly the ground at your site can shake buildings of each
        natural period. Enter its three values from your design code or site hazard report and Windforma finds the
        smallest single factor that lifts the 5 %-damped spectrum of the record to the required level at every period
        in the range around the building period. Two directions are combined as the square root of the sum of their
        squares and share one factor, which multiplies the scale factors above.</p>
        <p class="path" data-for-records>Take the range and the level from the edition of the code you design to. For amplitude-scaled
        records, ASCE 7-10 and KDS 41 17 00:2022 use 0.2 to 1.5 times the building period. ASCE 7-10 asks for 100 %;
        KDS asks for 117 % with two directions and 90 % with one, and fixes TL at 5 s. Leave the level empty for 100 %, or, with
        design values to KDS 41 17 00 chosen below, for what KDS asks. Leave SDS, SD1 and TL empty to skip.</p>
        <p class="path" data-for-records>Design codes apply this rule to the average spectrum of a suite. With several records Windforma
        therefore fits every record to the design spectrum and lifts them together until their average reaches the
        required level. Scaling each record on its own asks more of every record.</p>
        <p class="path">Building in Korea? Choose the seismic zone and the site class, and Windforma works
        S<sub>DS</sub> and S<sub>D1</sub> out by KDS 41 17 00:2022. The site class describes the ground under the
        building and comes from the ground investigation. S1: bedrock within 1 m of the surface; for buildings KDS
        also allows S1 when it lies within 3 m. S2 and S3: bedrock 1 to 20 m down, S2 when shear waves travel through
        the soil above it at 260 m/s or more, S3 below that. S4 and S5: bedrock deeper than 20 m, S4 at 180 m/s or
        more, S5 below that. Where the ground data are not sufficient and S5 can be ruled out, KDS allows S4. Two
        entries carry an adjustment of KDS: S4 with soil at 360 m/s or more takes 80 % of F<sub>v</sub>, and S5 with
        an unclear bedrock depth takes 110 % of F<sub>a</sub> and F<sub>v</sub>. Site class S6 needs a site-specific
        study: enter S<sub>DS</sub> and S<sub>D1</sub> from it.</p>
        <div class="setup-fields" data-site="/design-spectrum.json">
          <div class="setup-field"><label for="site-zone">Site in Korea</label>
            <select id="site-zone" name="site_zone">{zones}</select></div>
          <div class="setup-field"><label for="site-class">Site class of the ground</label>
            <select id="site-class" name="site_class">{grounds}</select></div>
          <label>S from the hazard map (g, optional)<input name="site_map" type="number" step="any" min="0"
            value="{escape(values.get("site_map", ""))}"></label></div>
        <p class="path site-result" data-site-result role="status"></p>
        <div class="setup-fields">{fields["design"]}
          <div class="setup-field" data-for-records><label for="suite-scaling">With several records, scale</label>
            <select id="suite-scaling" name="suite_scaling">{modes}</select></div></div></details>
      <details{designing}><summary>Design values to KDS 41 17 00 (optional)</summary>
        <p class="path">The analysis is elastic: it assumes that nothing in the frame yields. A real frame is designed
        to yield in a controlled way during a strong earthquake, so KDS 41 17 00:2022 divides the elastic forces by the
        response modification factor R of the structural system and multiplies them by the importance factor
        I<sub>E</sub> of the building. The base shear may not fall below 85 % of the equivalent static base shear.
        Story drift is the elastic drift times C<sub>d</sub> / R, compared with the allowable drift of the seismic
        class.</p>
        <p class="path">Choose the system and the class of your building and Windforma states these design values
        beside the elastic response. They need the design spectrum above and either a suite of at least three records
        or a response spectrum analysis. Both then state the design force of every column and beam as well. The
        importance of the building comes from KDS 41 10 05: ask your architect or the building authority. It sets the seismic class,
        the factor on the earthquake forces, the allowable drift and the factor on the snow.</p>
        <div class="setup-fields"><div class="setup-field"><label for="design-system">Structural system</label>
            <select id="design-system" name="design_system">{systems}</select></div>
          <div class="setup-field"><label for="seismic-class">Importance and seismic class</label>
            <select id="seismic-class" name="seismic_class">{grades}</select></div></div>
        <p class="path">A column or a beam is designed for the earthquake together with the weight it
        carries. Enter the live load of the floors, and Windforma puts it with the floor weight and the roof live load on
        the beams, solves the frame and combines the member forces with the earthquake by the strength design
        combinations of KDS 41 12 00, 1.7.1. Take the live load of your use from the design load code. Leave it empty to
        skip.</p>
        <div class="setup-fields">{field(values, "live_load", "Live load of the floors (kN/m², optional)", "", "optional")}
          {field(values, "roof_live_load", "Roof live load (kN/m²)", "", "optional")}
          {check_box(values, "parking_or_assembly", "Parking or public assembly")}
          {check_box(values, "storage", "Storage: a quarter of the live load counts as mass in an earthquake")}
          {check_box(values, "roof_in_use", "The roof is used: garden, terrace, walkway, assembly or helipad")}</div>
        <p class="path">A roof that nobody uses carries at least 1 kN/m² for maintenance (KDS 41 12 00, Table 3.2-1). A roof that people
        use carries an ordinary live load, for example 3 kN/m² for a walkway and 5 kN/m² for a garden or assembly: enter it and tick the
        last box, because it then acts together with the earthquake. Where people gather on the roof, also tick <strong>Parking or public
        assembly</strong>: the live load then keeps its full factor. Where a floor carries no live load at all, enter 0.</p>
        {workspace_snow.fields(values, importance=False)}
        <p class="path">For a reinforced concrete frame Windforma can also size the steel of every beam for these
        combinations, by KDS 14 20 20 and KDS 14 20 22: the main bars at the top and the bottom, and the stirrups. For
        the intermediate moment frame it adds the beam rules of KDS 14 20 80, 4.3. Enter the strengths from your drawings
        or your specification, and how far the centre of the main bars lies inside the concrete face: the cover, plus the
        stirrup, plus half a main bar. Needs the live load above. For the special moment frame it
        designs the shear from the bars placed (4.4 to 4.6), and needs the bars of the columns too. Not for a steel frame. Leave all four empty to skip. To size the columns as
        well, enter how many main bars stand along each face of a column, for example 4 for twelve bars in all.
        Windforma then places real bars; you can choose their sizes.</p>
        <div class="setup-fields">{beams}</div></details></fieldset>
    <fieldset><legend>5 · Damping, gravity and check</legend>
      <p class="path"><span data-for-records>Damping is the energy the building loses as it sways; 5 % is the usual
      assumption for concrete frames in earthquakes and 2 % for steel.</span><span data-for-spectrum>Damping is the
      energy the building loses as it sways; the design spectrum already contains 5 %.</span> Story drift is how far
      one floor moves relative to the floor below, divided by the story height. The design values above compare it with the limit of KDS
      by themselves; enter a limit here only when you have one for the elastic response.</p>
      <p class="path">When a floor sways, the weight above it no longer sits straight over the columns and pushes the
      story further over. This is the P-Δ effect. Include it to let the weight of every floor mass act on the columns.
      With the live load above, Windforma uses the full dead, live and roof loads for this. The factor multiplies the
      floor weight where no live load is given; keep it at 1 or more.</p>
      <div class="setup-fields">{field(values, "damping", "Damping (% of critical)", "5", "number")}
        <div class="setup-field"><label for="gravity-effect">Weight of the building (P-Δ)</label>
          <select id="gravity-effect" name="gravity">{gravity}</select></div>
        {field(values, "gravity_factor", "Gravity load (× floor weight)", "1", "optional")}
        {field(values, "drift_limit", "Your own limit on the elastic drift (%, optional)", "", "optional")}</div></fieldset>
    <button class="primary" type="submit">Run analysis</button>
    <p class="path">Requires the structural extra. <span data-for-records>The analysis time step is chosen and checked
    automatically; a 24-second record of a ten-story frame takes a few seconds.</span><span data-for-spectrum>A response
    spectrum analysis of a ten-story frame takes about a second.</span></p></form>
    {analysis_sheet("Running the earthquake analysis")}
    <script src="{static_url("time-history-form.js")}" defer></script>'''


def number(values, key, label, *, low=0.0, optional=False):
    text = values.get(key, "").strip()
    if not text:
        if optional:
            return None
        raise ValueError(f"Enter the {label}.")
    try:
        value = float(text)
    except ValueError as error:
        raise ValueError(f"The {label} must be a number.") from error
    if not isfinite(value) or value <= low:
        raise ValueError(f"The {label} must be greater than {low:g}.")
    return value


def whole(values, key, label, most):
    text = values.get(key, "").strip()
    if not text.isascii() or not text.isdigit() or not 1 <= int(text) <= most:
        raise ValueError(f"Enter the {label} as a whole number from 1 to {most}.")
    return int(text)


def lines(bays, width):
    return [round((index - bays / 2) * width, 9) for index in range(bays + 1)]


def record_name(filename, index):
    stem = Path((filename or "").replace("\\", "/")).stem
    text = "".join(character for character in stem if character.isprintable()).strip().lstrip("-").strip()[:NAME_LENGTH - 8]
    return text or f"Record {index}"


def distinct(names):
    taken, result = set(), []
    for name in names:
        candidate, count = name, 1
        while candidate in taken:
            count += 1
            candidate = f"{name} ({count})"
        taken.add(candidate)
        result.append(candidate)
    return result


def direction_scales(values):
    scales = {}
    for axis in GROUND:
        text = values.get(f"scale_{axis}", "").strip()
        if text:
            try:
                scales[axis] = float(text)
            except ValueError as error:
                raise ValueError(f"The scale factor along {axis.upper()} must be a number.") from error
            if not isfinite(scales[axis]) or scales[axis] == 0:
                raise ValueError(f"The scale factor along {axis.upper()} must not be zero. Clear it to leave the direction out.")
    return scales


def chosen_suite(values, uploads):
    scales = direction_scales(values)
    if values.get("motion") == "sample":
        suite = [("Built-in sample", {axis: SEISMIC_RECORDS[axis].read_bytes() for axis in scales})]
    elif values.get("motion") == "suite":
        suite = [(name, {axis: paths[axis].read_bytes() for axis in scales}) for name, paths in SUITE_RECORDS]
    elif values.get("motion") == "upload":
        files = {axis: sorted(((name or "", raw) for name, raw in uploads.get(axis, ()) if raw), key=lambda item: item[0].lower())
                 for axis in GROUND}
        for axis in GROUND:
            if axis in scales and not files[axis]:
                raise ValueError(f"Choose a record file along {axis.upper()}, or clear its scale factor.")
            if files[axis] and axis not in scales:
                raise ValueError(f"Enter a scale factor along {axis.upper()} for the uploaded record.")
        used = [files[axis] for axis in scales]
        if len({len(group) for group in used}) > 1:
            raise ValueError("Choose the same number of record files along X and Y. They are paired in alphabetical order of their names.")
        count = len(used[0]) if used else 0
        if count > MOST:
            raise ValueError(f"A suite holds up to {MOST} records.")
        names = distinct([record_name(used[0][index][0], index + 1) for index in range(count)])
        suite = [(names[index], {axis: files[axis][index][1] for axis in scales}) for index in range(count)]
    else:
        raise ValueError("Choose the built-in sample, the built-in suite, your own records or the design spectrum only.")
    if not scales:
        raise ValueError("Choose at least one ground motion direction.")
    if any(len(raw) > UPLOAD_LIMIT for _, records in suite for raw in records.values()):
        raise ValueError("A ground motion file exceeds 8 MiB.")
    return suite, scales


def building_shape(values):
    stories = whole(values, "stories", "number of stories", MAX_LEVELS)
    bays = [whole(values, f"bays_{axis}", f"number of bays along {axis.upper()}", MAX_LINES - 1) for axis in GROUND]
    typical = number(values, "story_height", "story height")
    first = number(values, "first_story_height", "first story height", optional=True) or typical
    widths = [number(values, f"bay_{axis}", f"bay width along {axis.upper()}") for axis in GROUND]
    shape = {
        "story_heights_m": [first, *[typical] * (stories - 1)],
        "column_lines_x_m": lines(bays[0], widths[0]),
        "column_lines_y_m": lines(bays[1], widths[1]),
        "column_width_x_m": number(values, "column_width", "column width"),
        "column_depth_y_m": number(values, "column_depth", "column depth"),
        "beam_width_m": number(values, "beam_width", "beam width"),
        "beam_depth_m": number(values, "beam_depth", "beam depth"),
    }
    check_sizes(shape)
    return shape, bays, bays[0] * widths[0] * bays[1] * widths[1]


def permanent_masses(values, shape):
    floor = number(values, "floor_mass", "floor mass", optional=True)
    roof = number(values, "roof_mass", "roof mass", optional=True) or floor
    if floor and roof:
        return [*[floor * 1000] * (len(shape["story_heights_m"]) - 1), roof * 1000], {}
    built = build_up(values)
    worked = masses_kg(shape, built)
    return [*worked[:-1], roof * 1000 if roof else worked[-1]], {BUILD_UP_KEY: built}


def floor_weight_answer(values):
    shape, _, _ = building_shape(values)
    masses, built = permanent_masses(values, shape)
    return {"typed": not built, **workspace_floor_weight.answer({**shape, BUILD_UP_KEY: built[BUILD_UP_KEY] if built else build_up(values)}),
            "floor_mass_t": masses[workspace_floor_weight.typical_floor(len(masses))] / 1000, "roof_mass_t": masses[-1] / 1000}


def model_bytes(values, scales):
    shape, bays, area = building_shape(values)
    stories = len(shape["story_heights_m"])
    try:
        damping = float(values.get("damping", "").strip())
    except ValueError as error:
        raise ValueError("Enter damping in percent of critical.") from error
    if not isfinite(damping) or not 0 <= damping < 100:
        raise ValueError("Damping must be at least 0 and below 100 % of critical.")
    count = element_count(bays[0] + 1, bays[1] + 1, stories)
    if count > WORKSPACE_ELEMENTS:
        raise ValueError(f"The frame has {count:,} members. The workspace runs up to {WORKSPACE_ELEMENTS:,}; "
                         "use the analyze-ground-motion command for larger frames.")
    permanent, built = permanent_masses(values, shape)
    stored, snow = counted_live_load(values, area)
    model = {
        "schema_version": 1,
        **shape,
        "story_mass_kg": [*[mass + stored for mass in permanent[:-1]], permanent[-1] + snow],
        **({PERMANENT_KEY: permanent} if stored or snow else {}),
        **built,
        "youngs_modulus_pa": young(values),
        "poisson_ratio": 0.2,
        "damping_ratio": damping / 100,
        **gravity_factor(values),
        "modes": min(3 * stories, 12),
        "record_scale": scales,
        "steps_per_sample": None,
    }
    return (json.dumps(model, indent=2) + "\n").encode()


def steel_frame(values):
    system = values.get("design_system", "")
    return bool(system) and system not in CONCRETE_SYSTEMS


def young(values):
    entered = number(values, "youngs_modulus", "Young’s modulus", optional=True)
    if entered is not None:
        return entered * 1e9
    if steel_frame(values):
        return STEEL_GPA * 1e9
    try:
        strength = float(values.get("concrete_strength", ""))
    except ValueError:
        return CONCRETE_GPA * 1e9
    low, high = CONCRETE_RANGE_MPA
    return round(elastic_modulus_mpa(strength)) * 1e6 if low <= strength <= high else CONCRETE_GPA * 1e9


def build_up(values):
    found = {}
    for key, label, default, _ in FLOORS[:len(FLOOR_INPUTS)]:
        text = values.get(key, default).strip() or "0"
        try:
            found[key] = float(text)
        except ValueError as error:
            raise ValueError(f"{label} must be a number.") from error
    return read_build_up({FLOOR_FRAME: "steel" if steel_frame(values) else "concrete", **found})


def gravity_factor(values):
    choice = values.get("gravity", "")
    if choice == "omit":
        return {}
    if choice != "include":
        raise ValueError("Choose whether to include the weight of the building (P-Δ).")
    return {GRAVITY_KEY: number(values, "gravity_factor", "gravity load factor")}


def drift_limit(values):
    text = values.get("drift_limit", "").strip()
    if not text:
        return None
    try:
        limit = float(text)
    except ValueError as error:
        raise ValueError("The story drift limit must be a number in percent.") from error
    if not isfinite(limit) or limit <= 0:
        raise ValueError("The story drift limit must be greater than zero.")
    return text


def chosen_site(values):
    zone = values.get("site_zone", "")
    if not zone:
        return None
    if zone not in ZONE_FACTORS_G:
        raise ValueError("Choose the seismic zone from the list.")
    choice = values.get("site_class", "")
    if not choice or choice not in dict(SITE_CLASSES):
        raise ValueError("Choose the site class of the ground, or enter SDS, SD1 and TL yourself.")
    site_class, option = SITE_VARIANTS.get(choice, (choice, None))
    site = {"seismic_zone": zone, "site_class": site_class}
    if option:
        site[option] = True
    mapped = number(values, "site_map", "effective ground acceleration of the hazard map", optional=True)
    if mapped is not None:
        site["map_acceleration_g"] = mapped
    site_spectrum(site)
    return site


def site_options(site):
    return ["--seismic-zone", site["seismic_zone"], "--site-class", site["site_class"],
            *(["--map-acceleration", repr(site["map_acceleration_g"])] if "map_acceleration_g" in site else []),
            *(["--stiff-deep-soil"] if site.get(STIFF_DEEP) else []),
            *(["--bedrock-depth-unclear"] if site.get(UNCLEAR_DEPTH) else [])]


def spectrum_options(values, missing):
    site = chosen_site(values)
    if site is not None:
        return site_options(site)
    entered = {key: values.get(key, "").strip() for key in DESIGN_REQUIRED}
    if not any(entered.values()) and missing is None:
        return []
    if not all(entered.values()):
        raise ValueError(missing or "To scale to a design spectrum, enter SDS, SD1 and TL, or clear all three.")
    for key, label in (("design_sds", "design acceleration SDS"), ("design_sd1", "design acceleration SD1"),
                       ("design_long_period", "long-period transition TL")):
        number(values, key, label)
    return ["--design-sds", entered["design_sds"], "--design-sd1", entered["design_sd1"],
            "--design-long-period", entered["design_long_period"]]


def design_options(values, code_level=1.0):
    spectrum = spectrum_options(values, None)
    if not spectrum:
        return []
    lower = number(values, "scaling_lower", "start of the scaling range")
    upper = number(values, "scaling_upper", "end of the scaling range")
    level = number(values, "scaling_level", "required level in percent", optional=True)
    ratio = code_level if level is None else level / 100
    return [*spectrum, "--scaling-range", repr(lower), repr(upper), "--scaling-ratio", repr(ratio)]


def design_choice(values):
    system, grade = values.get("design_system", ""), values.get("seismic_class", "")
    if not system:
        if grade:
            raise ValueError("Choose the structural system for the design values, or clear the seismic class.")
        return []
    if system not in SYSTEMS:
        raise ValueError("Choose the structural system for the design values from the list.")
    if grade not in CLASSES:
        raise ValueError("Choose the seismic class of the building for the design values.")
    return ["--design-system", system.replace("_", "-"), "--seismic-class", grade]


def snow_values(values):
    grade = values.get("seismic_class", "")
    return {**values, workspace_snow.IMPORTANCE: SNOW_IMPORTANCE[grade]} if grade in SNOW_IMPORTANCE else values


def gravity_choice(values, design):
    snow = workspace_snow.options(snow_values(values), bool(values.get("live_load", "").strip()))
    live, roof = values.get("live_load", "").strip(), values.get("roof_live_load", "").strip()
    if not live:
        if roof or any(values.get(key) for key in ("parking_or_assembly", *ROOF_AND_STORAGE)):
            raise ValueError("Enter the live load of the floors to combine the member forces with gravity, or clear the load on "
                             "the roof and the boxes beside it.")
        return []
    if not design:
        raise ValueError("Load combinations need the design member forces: choose the structural system and the seismic "
                         "class, or clear the live load.")
    options = ["--live-load", str(loads_number(values, "live_load", "live load"))]
    if roof:
        options += ["--roof-live-load", str(loads_number(values, "roof_live_load", "roof live load"))]
    if values.get("roof_in_use") == "yes" and not roof:
        raise ValueError("Enter the load of people on the roof: 3 kN/m² for a walkway and 5 kN/m² for a garden or assembly "
                         "(KDS 41 12 00, Table 3.2-1).")
    options += [option for key, option in ROOF_AND_STORAGE_OPTIONS.items() if values.get(key) == "yes"]
    return options + (["--parking-or-assembly"] if values.get("parking_or_assembly") == "yes" else []) + snow


def counted_live_load(values, area):
    if not values.get("live_load", "").strip():
        return 0.0, 0.0
    stored = STORAGE_MASS_SHARE * loads_number(values, "live_load", "live load") if values.get("storage") == "yes" else 0.0
    snow = workspace_snow.seismic_weight_kn_m2(snow_values(values))
    return stored * 1000 * area / GRAVITY_M_S2, snow * 1000 * area / GRAVITY_M_S2


def loads_number(values, key, label):
    try:
        value = float(values[key])
    except ValueError as error:
        raise ValueError(f"The {label} must be a number, in kN/m².") from error
    if not isfinite(value) or value < 0:
        raise ValueError(f"The {label} must be zero or more, in kN/m².")
    return value


def code_design(values, suite, scaled):
    options = design_choice(values)
    if options and len(suite) < FEWEST_RECORDS:
        raise ValueError(f"Design values need a suite of at least {FEWEST_RECORDS} records. Choose the built-in suite, upload "
                         f"{FEWEST_RECORDS} or more records, or choose the design spectrum only.")
    if options and not scaled:
        raise ValueError("Design values need the design spectrum: enter SDS, SD1 and TL under Scale to a design spectrum.")
    return options


def store_root(parent, name):
    root = parent / name
    if root.is_symlink():
        raise ValueError("The time history folder must be inside the workspace.")
    return root


def saved_folder(parent, name, key):
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("Unknown time history.")
    root = store_root(parent, name)
    path = next((entry for entry in root.iterdir() if entry.name == key), None) if root.is_dir() else None
    if path is None or path.is_symlink() or not path.is_dir():
        raise FileNotFoundError("This saved time history is unavailable.")
    return path


def suite_scaling(values):
    mode = values.get("suite_scaling") or SUITE_MEAN
    if mode not in dict(SUITE_SCALING):
        raise ValueError("Choose how to scale several records: by their average or each on its own.")
    return mode


def exchange_choice(values, suite, scales):
    choice = values.get("orientation") or ORIENTATIONS[0][0]
    if choice not in dict(ORIENTATIONS):
        raise ValueError("Choose the directions of each record: as supplied, or also with X and Y exchanged.")
    if choice == ORIENTATIONS[0][0]:
        return False
    if len(suite) < 2:
        raise ValueError("Exchanging X and Y applies to several records. Choose the built-in suite or at least two records.")
    if set(scales) != set(GROUND) or scales["x"] != scales["y"]:
        raise ValueError("To exchange X and Y, shake both directions and give them the same scale factor.")
    return True


def follow_analysis(command, watch, limit_s=None):
    environment = {**os.environ, VARIABLE: "1"} if watch is not None else None
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment)
    messages = []
    expired = Event()

    def read_messages():
        for line in process.stderr:
            text = line.decode(errors="replace").rstrip("\r\n")
            if watch is None or not text.startswith(PREFIX):
                messages.append(text)
                continue
            try:
                record = json.loads(text.removeprefix(PREFIX))
            except ValueError:
                continue
            if isinstance(record, dict):
                watch(record)

    def stop():
        expired.set()
        process.kill()

    reader = Thread(target=read_messages, name="windforma-analysis-progress", daemon=True)
    timer = Timer(TIME_LIMIT_S if limit_s is None else limit_s, stop)
    reader.start()
    timer.start()
    try:
        output = process.stdout.read()
        code = process.wait()
    finally:
        timer.cancel()
        process.kill()
        reader.join(5)
        process.stdout.close()
        process.stderr.close()
    if expired.is_set():
        raise TimeoutError
    return code, output, messages


def run_analysis(root, inputs, command_for, hashes, failure, watch=None, record=RECORD, limit_s=None):
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root, prefix=".calculating-") as directory:
        staging = Path(directory)
        for filename, raw in inputs.items():
            (staging / filename).write_bytes(raw)
        try:
            code, output, messages = follow_analysis([sys.executable, "-m", "windforma", *command_for(staging)], watch, limit_s)
        except TimeoutError as error:
            raise ValueError("OpenSees did not finish in time. Shorten the record or use fewer stories.") from error
        if code not in (0, 2):
            raise ValueError(next((line.removeprefix("windforma: ") for line in messages if line.startswith("windforma: ")), failure))
        report = json.loads(output)
        key = sha256(output).hexdigest()
        (staging / record).write_bytes(output)
        try:
            staging.rename(root / key)
        except OSError as error:
            if error.errno not in (EEXIST, ENOTEMPTY):
                raise
            existing = root / key
            read_saved_file(existing / record, key)
            for filename, digest in hashes(report).items():
                read_saved_file(existing / filename, digest)
    return key


def input_hashes(names):
    return lambda report: {filename: report["sha256"][name] for filename, name in names.items()}


def suite_file(index, axis):
    return f"record-{index + 1:02d}-{axis}.txt"


def suite_report(index, turned=False):
    return f"{REPORTS}/record-{index + 1:02d}{'-exchanged' if turned else ''}.json"


def suite_hashes(summary):
    files = {MODEL: summary["sha256"]["model"]}
    for index, row in enumerate(summary["records"]):
        files[suite_report(index)] = row["report_sha256"]
        if "exchanged" in row:
            files[suite_report(index, True)] = row["exchanged"]["report_sha256"]
        for name, digest in row["sha256"].items():
            files[suite_file(index, name.removeprefix("record_"))] = digest
    return files


def ground_hashes(report):
    return {MODEL: "model", **{GROUND[axis]: f"record_{axis}" for axis in report["excitation"]["components"]}}


def watched(progress, stages, run, parts=()):
    watch = PROGRESS.watch(progress, stages, parts)
    completed = False
    try:
        key = run(watch)
        completed = True
        return key
    finally:
        PROGRESS.finish(progress, completed)


def run_ground_motion(workspace, values, uploads, progress=""):
    suite, scales = chosen_suite(values, uploads)
    model = model_bytes(values, scales)
    limit = drift_limit(values)
    design = design_options(values, RECORDED_LEVEL[len(scales)] if values.get("design_system") else 1.0)
    code = code_design(values, suite, design)
    loads = gravity_choice(values, code)
    beams = workspace_beam_design.options(values, bool(loads), values.get("design_system", ""))
    columns = workspace_column_design.options(values, beams)
    loads += beams + columns + workspace_bar_layout.options(values, beams, columns)
    stages = ground_stages(bool(design), GRAVITY_KEY in json.loads(model))
    exchange = exchange_choice(values, suite, scales)
    if len(suite) > 1:
        return suite_url(run_suite(workspace, model, suite, limit, design + code + loads, suite_scaling(values), exchange,
                                   stages, progress, bool(loads), values.get("design_system", "") in CONCRETE_SYSTEMS))
    records = suite[0][1]
    inputs = {MODEL: model, **{GROUND[axis]: raw for axis, raw in records.items()}}

    def command(staging):
        options = ["analyze-ground-motion", "--model", str(staging / MODEL)]
        for axis in records:
            options += [f"--record-{axis}", str(staging / GROUND[axis])]
        return options + (["--drift-limit-pct", limit] if limit else []) + design

    hashes = input_hashes({MODEL: "model", **{GROUND[axis]: f"record_{axis}" for axis in records}})
    return history_url(watched(progress, stages, lambda watch: run_analysis(
        store_root(workspace, STORE), inputs, command, hashes, "OpenSees could not complete the time history.", watch)))


def run_suite(workspace, model, suite, limit, design, mode, exchange, parts, progress="", loads=False, cracked=False):
    names = [name for name, _ in suite]
    runs = [label for name in names for label in ((name, f"{name} · X and Y exchanged") if exchange else (name,))]
    axes = list(suite[0][1])
    inputs = {MODEL: model, **{suite_file(index, axis): raw for index, (_, records) in enumerate(suite) for axis, raw in records.items()}}

    def command(staging):
        options = ["analyze-ground-motion-suite", "--model", str(staging / MODEL), "--scaling", mode.replace("_", "-"),
                   "--reports-dir", str(staging / REPORTS)]
        for axis in axes:
            options += [f"--records-{axis}", *(str(staging / suite_file(index, axis)) for index in range(len(suite)))]
        return (options + (["--drift-limit-pct", limit] if limit else []) + design
                + (["--exchange-components"] if exchange else []) + ["--names", *names])

    return watched(progress, suite_stages(runs, loads, cracked), lambda watch: run_analysis(
        store_root(workspace, SUITE_STORE), inputs, command, suite_hashes, "OpenSees could not complete the record suite.", watch,
        SUITE_RECORD, min(SUITE_TIME_LIMIT_S, TIME_LIMIT_S * len(runs))), parts)


def run_gust(case, frame_folder, files, wind, limit, progress=""):
    if not 0 < len(wind) <= UPLOAD_LIMIT:
        raise ValueError("Choose a wind speed CSV up to 8 MiB.")

    def command(staging):
        options = ["analyze-gust", "--case", str(case.resolve()), "--loads", str(files["loads"]), "--schedule", str(files["schedule"]),
                   "--model", str(files["model"]), "--wind", str(staging / WIND)]
        return options + (["--drift-limit-pct", limit] if limit else [])

    return watched(progress, GUST_STAGES, lambda watch: run_analysis(
        store_root(frame_folder, GUST_STORE), {WIND: wind}, command, input_hashes({WIND: "wind_record"}),
        "OpenSees could not complete the gust time history.", watch))


def roof_peak(report):
    roof = report["levels"][-1]
    return max(((roof["peak_displacement_m"][axis]["signed"], axis.upper()) for axis in GROUND), key=lambda item: abs(item[0]))


def summary_label(report):
    value, axis = roof_peak(report)
    state = "verified" if report["verified"] else "review checks"
    if report["excitation"]["type"] == "wind_gust":
        wind = report["excitation"]
        return (f'{wind["mean_speed_m_s"]:.1f} m/s mean · gusts to {wind["peak_speed_m_s"]:.1f} m/s · {wind["duration_s"]:g} s · '
                f'roof {abs(value) * 1000:.1f} mm {axis} · {state}')
    strongest = max(c["peak_ground_acceleration_g"] for c in report["excitation"]["components"].values())
    gravity = " · P-Δ" if "p_delta" in report else ""
    return (f'{len(report["levels"])} stories · {strongest:.3f} g · {report["excitation"]["duration_s"]:g} s{gravity} · '
            f'roof {abs(value) * 1000:.1f} mm {axis} · {state}')


def suite_design(summary, quantity, level=None):
    source = summary[quantity] if level is None else summary["levels"][level][quantity]
    return max(((source[axis]["design"], axis.upper()) for axis in GROUND), key=lambda item: item[0])


def suite_label(summary):
    statistic = summary["statistic"]
    value, axis = suite_design(summary, "peak_displacement_m", -1)
    rule = "mean of the peaks" if statistic["rule"] == "mean" else "largest peak"
    state = "verified" if summary["verified"] else "review checks"
    gravity = " · P-Δ" if "p_delta" in summary else ""
    turned = " · X and Y exchanged" if statistic.get("components_exchanged") else ""
    code = " · KDS design values" if DESIGN_KEY in summary else ""
    return (f'{statistic["record_count"]} records{turned} · {rule} · {len(summary["levels"])} stories{gravity}{code} · '
            f'roof {value * 1000:.1f} mm {axis} · {state}')


def saved_histories(parent, name, record=RECORD, kind=KIND, label=None):
    root = store_root(parent, name)
    if not root.is_dir():
        return []
    entries = []
    for entry in root.iterdir():
        if re.fullmatch(r"[0-9a-f]{64}", entry.name) and not entry.is_symlink() and entry.is_dir():
            try:
                entries.append((entry.stat().st_mtime_ns, entry))
            except OSError:
                continue
    rows = []
    for _, entry in sorted(entries, reverse=True)[:LISTED]:
        path = entry / record
        try:
            if path.is_symlink() or not path.is_file():
                continue
            report = json.loads(path.read_bytes())
            if report.get("kind") == kind:
                rows.append((entry.name, (label or summary_label)(report)))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return rows


def saved_section(rows, url_for, heading, anchor):
    if not rows:
        return ""
    links = "".join(f'<li><a href="{escape(url_for(key))}">{icon("history", 16)}{escape(label)}</a></li>' for key, label in rows)
    return (f'<section class="diagnostics" aria-labelledby="{anchor}"><h2 id="{anchor}">{heading}</h2>'
            f'<ul class="link-list">{links}</ul></section>')


def setup_page(token, workspace, values=None, error="", spectra=""):
    saved = saved_section(saved_histories(workspace, STORE), history_url, "Saved earthquake time histories", "saved-histories")
    suites = saved_section(saved_histories(workspace, SUITE_STORE, SUITE_RECORD, SUITE_KIND, suite_label), suite_url,
                           "Saved record suites", "saved-suites")
    return f'''<div class="page-head"><div><p class="eyebrow">OpenSees time history</p><h1>Earthquake time history</h1>
      <p>Shake a building frame with a recorded ground motion and follow every floor through time: displacement, story
      drift, floor acceleration and base shear, each checked against an independent solution. Without a record, a
      response spectrum analysis gives the peak response to a design spectrum.</p></div>
      <div class="head-actions"><a class="secondary" href="/example/time-history">Open the solved example</a>
        <a class="secondary" href="/example/time-history-suite">Open the solved suite of seven records</a>
        <a class="secondary" href="/example/response-spectrum">Open the solved response spectrum analysis</a></div></div>
    {setup_form(token, values, error)}{suites}{spectra}{saved}
    <section class="diagnostics" aria-labelledby="wind-entry"><h2 id="wind-entry">Wind gust time history</h2>
      <div class="panel padded"><p>Gust loading starts from a frame analysis under CFD story loads. Open a saved frame
      analysis of your case and add a wind speed record there, or study the
      <a href="/example/gust-history">solved gust example</a>.</p></div></section>'''


def gust_panel(name, frame, token, rows, error=""):
    note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    saved = saved_section(rows, lambda key: gust_url(name, frame, key), "Saved gust time histories", "saved-gusts")
    return f'''<section class="diagnostics screen-only" aria-labelledby="gust-heading"><h2 id="gust-heading">Gust time history</h2>
    <form method="post" action="/gust-history" enctype="multipart/form-data" class="panel setup" id="gust-setup"
      data-busy="Running OpenSees…" data-analysis-progress="/analysis-progress"><input type="hidden" name="progress">
      <p>Let the story loads of this analysis rise and fall with a wind speed record. Each load is multiplied by the
      squared ratio of the wind speed to the record mean, so the record mean reproduces the CFD loads.</p>
      {note}<input type="hidden" name="token" value="{escape(token)}"><input type="hidden" name="name" value="{escape(name)}">
      <input type="hidden" name="result" value="{escape(frame)}">
      <div class="setup-fields"><div class="setup-field"><label for="wind-source">Record source</label>
          <select id="wind-source" name="source"><option value="sample">Built-in sample</option>
          <option value="upload">My own record</option></select></div>
        <label>Wind speed CSV<input type="file" name="record" accept=".csv,text/csv"></label>
        <label>Story drift limit (%, optional)<input name="drift_limit" type="number" step="any"></label></div>
      <p class="path">The built-in sample is a synthetic three-minute record with a 20 m/s mean. Your own CSV needs
      <code>time_s</code> and <code>along_wind_m_s</code> columns at equal time steps. A three-minute record sampled
      every 0.25 s takes about 20 seconds.</p>
      <button class="primary" type="submit">Run gust time history</button></form>
    {analysis_sheet("Running the gust time history")}{saved}</section>'''


def gust_wind(values, upload):
    if values.get("source") == "sample":
        return GUST_RECORD.read_bytes()
    if values.get("source") != "upload" or not upload:
        raise ValueError("Choose the built-in sample or upload a wind speed CSV.")
    return upload


def metric_tiles(report):
    levels, excitation = report["levels"], report["excitation"]
    roof_value, roof_axis = roof_peak(report)
    drift, story, axis = peak(levels, "peak_drift_ratio")
    shear, shear_axis = max(((report["base_shear_n"][a]["signed"], a.upper()) for a in GROUND), key=lambda item: abs(item[0]))
    acceleration, acceleration_axis = max(((levels[-1]["peak_acceleration_m_s2"][a]["signed"], a.upper()) for a in GROUND),
                                          key=lambda item: abs(item[0]))
    weight = sum(level["mass_kg"] for level in levels) * GRAVITY_M_S2
    height = levels[-1]["z_m"]
    mode = report["modes"][0]
    if excitation["type"] == "wind_gust":
        lead = (("Mean wind speed", f'{excitation["mean_speed_m_s"]:.1f}', "m/s",
                 f'turbulence intensity {excitation["turbulence_intensity"] * 100:.1f} %'),
                ("Peak gust load", f'{excitation["peak_load_factor"]:.2f}', "× mean",
                 f'gust speed {excitation["peak_speed_m_s"]:.1f} m/s'))
        floor = ("Peak roof acceleration", f"{abs(acceleration) / GRAVITY_M_S2 * 1000:.2f}", "milli-g", f"{acceleration_axis} direction")
    else:
        strongest, direction = max(((c["peak_ground_acceleration_g"], a.upper()) for a, c in excitation["components"].items()))
        scaling = report.get("spectrum_scaling") or report.get("suite_scaling")
        scaled = f' · scaled × {scaling["factor"]:.3f}' if scaling else ""
        lead = (("Peak ground acceleration", f"{strongest:.3f}", "g",
                 f'{direction} component · {excitation["duration_s"]:g} s record{scaled}'),)
        floor = ("Peak roof acceleration", f"{abs(acceleration) / GRAVITY_M_S2:.3f}", "g", f"{acceleration_axis} direction · absolute")
    tiles = (
        *lead,
        ("Peak roof displacement", f"{abs(roof_value) * 1000:,.1f}", "mm", f"{roof_axis} direction · {abs(roof_value) / height * 100:.2f} % of height"),
        ("Peak story drift", f"{abs(drift) * 100:.3f}", "%", f"{escape(story)} · {axis} direction"),
        ("Peak base shear", f"{abs(shear) / 1000:,.0f}", "kN", f"{shear_axis} direction · {abs(shear) / weight * 100:.1f} % of weight"),
        floor,
        ("First mode", f'{mode["period_s"]:.3f}', "s", f'{mode["frequency_hz"]:.3f} Hz' + (" · with P-Δ" if "p_delta" in report else "")),
    )
    return '<dl class="metrics">' + "".join(
        f'<div><dt>{label}</dt><dd>{value}<small>{unit}</small><span class="metric-note">{note}</span></dd></div>'
        for label, value, unit, note in tiles) + "</dl>"


def story_table(report):
    check = report.get("drift_check")
    gust = report["excitation"]["type"] == "wind_gust"
    scale, unit = (1000 / GRAVITY_M_S2, "milli-g") if gust else (1 / GRAVITY_M_S2, "g")
    usage = {}
    if check:
        for row in check["intervals"]:
            usage[row["id"]] = max(usage.get(row["id"], 0.), row["utilization_pct"])
    rows = []
    for level in reversed(report["levels"]):
        cells = [f'{level["z_m"]:g}']
        for quantity, factor, style in (("peak_displacement_m", 1000, ".2f"), ("peak_drift_ratio", 100, ".4f"),
                                        ("peak_acceleration_m_s2", scale, ".3f"), ("peak_story_shear_n", 0.001, ",.0f")):
            cells += [format(abs(level[quantity][axis]["signed"]) * factor, style) for axis in GROUND]
        extra = ""
        if check:
            percent = usage.get(level["id"], 0.)
            extra = f'<td><span class="utilization">{bar(percent)}<span>{percent:.1f} %</span></span></td>'
        rows.append(f'<tr><th scope="row">{escape(level["id"])}</th>' + "".join(f"<td>{cell}</td>" for cell in cells) + extra + "</tr>")
    heads = "".join(f'<th scope="col">{label} {axis} ({units})</th>' for label, units in (
        ("Displacement", "mm"), ("Drift", "%"), ("Acceleration", unit), ("Shear", "kN")) for axis in ("X", "Y"))
    limit_head = '<th scope="col">Share of drift limit</th>' if check else ""
    return f'''<div class="panel table-scroll" role="region" aria-label="Story response values" tabindex="0"><table>
      <thead><tr><th scope="col">Story</th><th scope="col">Top height (m)</th>{heads}{limit_head}</tr></thead>
      <tbody>{"".join(rows)}</tbody></table></div>'''


def check_grid(report):
    errors = report["errors"]
    notes = {
        "diaphragm_kinematics": f'Relative error {errors["diaphragm_kinematics_relative"]:.1e}.',
        "flexibility_reciprocity": f'Relative error {errors["flexibility_reciprocity_relative"]:.1e}.',
        "modal_frequencies": f'Relative error {errors["modal_frequency_relative"]:.1e}.',
        "newmark_solution": f'Largest relative difference {errors["newmark_relative"]:.1e}.',
        "time_step_accuracy": f'Largest peak difference {errors["peak_relative"] * 100:.2f} % (limit '
                              f'{report["tolerances"]["peak_relative"] * 100:g} %).',
    }
    if "p_delta_relative" in errors:
        notes["p_delta_stiffness"] = f'Relative error {errors["p_delta_relative"]:.1e}.'
    for key in ("member_equilibrium", "member_envelope"):
        if f"{key}_relative" in errors:
            notes[key] = f'Largest relative difference {errors[f"{key}_relative"]:.1e}.'
    scaling = report.get("spectrum_scaling")
    if scaling:
        notes["spectrum_scaling"] = (f'Ratio {scaling["independent_ratio"]:.4f} at {scaling["controlling_period_s"]:.3f} s '
                                     f'(tolerance {scaling["independent_tolerance"] * 100:g} %).')
    shown = tuple(check for check in CHECKS if check[0] in report["checks"])
    groups = [(report["checks"], (*shown, SCALING_CHECK) if scaling else shown)]
    if "pressure_transfer_checks" in report:
        groups.append((report["pressure_transfer_checks"], TRANSFER_CHECKS))
    items = []
    for source, checks in groups:
        for key, label, text in checks:
            passed = bool(source.get(key))
            detail = f'{text} {notes.get(key, "") if source is report["checks"] else ""}'.strip()
            items.append(f'<li data-state="{"passed" if passed else "review"}">{icon("check" if passed else "alert", 18)}'
                         f'<strong>{label} · {"passed" if passed else "review"}</strong><span>{detail}</span></li>')
    return f'<ul class="check-grid">{"".join(items)}</ul>'


def model_facts(report):
    model, frame, excitation = report["model"], report["frame"], report["excitation"]
    column, beam, damping = frame["sections"]["column"], frame["sections"]["beam"], frame["damping"]
    mass = sum(level["mass_kg"] for level in report["levels"])
    anchors = damping["anchor_periods_s"]
    if excitation["type"] == "wind_gust":
        record = (f'{excitation["duration_s"]:g} s · {excitation["samples"]:,} samples every {excitation["record_time_step_s"]:g} s')
        solvers = f'OpenSees {escape(str(report["opensees_version"]))} · OpenFOAM build {escape(str(report["openfoam_build"]))}'
    else:
        first = next(iter(excitation["components"].values()))
        scales = " · ".join(f'{axis.upper()} × {c["scale"]:g}' for axis, c in excitation["components"].items())
        record = f'{excitation["duration_s"]:g} s · {first["samples"]:,} samples every {first["time_step_s"]:g} s · scale {scales}'
        solvers = f'OpenSees {escape(str(report["opensees_version"]))}'
    gravity = report.get("p_delta")
    weight = (f'P-Δ included · {gravity["total_load_n"] / 1000:,.0f} kN on the columns · {weight_basis(gravity)}'
              if gravity else "Not included · first-order analysis")
    facts = (
        ("Frame", f'{len(frame["column_lines_x_m"]) - 1} × {len(frame["column_lines_y_m"]) - 1} bays · {len(report["levels"])} stories'),
        ("Members", f'{frame["column_count"]} columns · {frame["beam_count"]} beams'),
        ("Plan between outer lines", f'{frame["plan_m"][0]:g} × {frame["plan_m"][1]:g} m'),
        ("Columns", f'{model["column_width_x_m"]:g} × {model["column_depth_y_m"]:g} m · A {column["area_m2"]:.4g} m²'),
        ("Beams", f'{model["beam_width_m"]:g} × {model["beam_depth_m"]:g} m · A {beam["area_m2"]:.4g} m²'),
        ("Young’s modulus", f'{model["youngs_modulus_pa"] / 1e9:g} GPa · ν {model["poisson_ratio"]:g}'),
        ("Total mass", f"{mass / 1000:,.0f} t · weight {mass * GRAVITY_M_S2 / 1000:,.0f} kN"),
        ("Damping", f'Rayleigh · {damping["ratio"] * 100:g} % of critical at {anchors[0]:.3f} s and {anchors[1]:.3f} s'),
        ("Gravity", weight),
        ("Record", record),
        ("Analysis step", f'{report["time_step_s"]:.4g} s · {report["steps_per_sample"]} per record sample{refined(report)} · '
                          f'histories stored every {report["stored_step_s"]:.4g} s'),
        ("Solvers", solvers),
    )
    return '<dl class="fact-grid">' + "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in facts) + "</dl>"


def refined(report):
    count = report.get("time_step_refinements")
    return f' · halved {count} time{"s" if count != 1 else ""} to meet the time step check' if count else ""


def reading(report):
    levels, excitation = report["levels"], report["excitation"]
    roof_value, roof_axis = roof_peak(report)
    drift, story, axis = peak(levels, "peak_drift_ratio")
    shear = max(abs(report["base_shear_n"][a]["signed"]) for a in GROUND)
    weight = sum(level["mass_kg"] for level in levels) * GRAVITY_M_S2
    acceleration = max(abs(levels[-1]["peak_acceleration_m_s2"][a]["signed"]) for a in GROUND)
    points = [
        f'The roof moved up to <strong>{abs(roof_value) * 1000:,.1f} mm</strong> along {roof_axis}'
        + (" relative to the ground" if excitation["type"] == "ground_motion" else "")
        + f', which is {abs(roof_value) / levels[-1]["z_m"] * 100:.2f} % of the building height.',
        f'The largest story drift is <strong>{abs(drift) * 100:.3f} %</strong> in {escape(story)} along {axis}. '
        'Compare it with the drift limit of your design code; drift governs damage to partitions and cladding.',
        f'The columns carried up to <strong>{shear / 1000:,.0f} kN</strong> of base shear, {shear / weight * 100:.1f} % of the building weight.',
    ]
    if excitation["type"] == "wind_gust":
        statistics = report["roof_statistics"][roof_axis.lower()]
        points.append(f'The mean wind alone holds the roof at {abs(statistics["mean_m"]) * 1000:,.1f} mm; gusts add a '
                      f'standard deviation of {statistics["standard_deviation_m"] * 1000:,.1f} mm around it.')
        points.append(f'Roof acceleration reaches <strong>{acceleration / GRAVITY_M_S2 * 1000:.2f} milli-g</strong>, '
                      'the quantity that occupant comfort criteria limit.')
    else:
        strongest = max(c["peak_ground_acceleration_g"] for c in excitation["components"].values())
        points.append(f'The roof accelerated up to <strong>{acceleration / GRAVITY_M_S2:.3f} g</strong>, '
                      f'{acceleration / GRAVITY_M_S2 / strongest:.1f} times the peak ground acceleration.')
        gravity = report.get("p_delta")
        if gravity:
            largest = gravity["largest_stability_coefficient"]
            points.append(f'The weight of the building on the swaying columns (P-Δ) is included. It lengthens the first period by '
                          f'{(gravity["period_ratio"] - 1) * 100:.1f} %, and the largest stability coefficient is '
                          f'<strong>θ = {largest["value"]:.3f}</strong> in {escape(largest["story"])} along {largest["axis"].upper()}.')
        scaling = report.get("spectrum_scaling")
        if scaling:
            low, high = scaling["period_range_s"]
            points.insert(0, f'The record was multiplied by <strong>{scaling["factor"]:.3f}</strong> so that its 5 %-damped '
                             f'spectrum stays at or above {required_level(scaling)} from {low:.2f} s to {high:.2f} s. '
                             f'It only just reaches that level at {scaling["controlling_period_s"]:.2f} s.')
        together = report.get("suite_scaling")
        if together:
            points.insert(0, f'This record is one of a suite. It was multiplied by <strong>{together["factor"]:.3f}</strong>: '
                             f'{together["fit_factor"]:.3f} fits its spectrum to the design spectrum and '
                             f'{together["suite_factor"]:.3f} lifts the whole suite until the average spectrum reaches the '
                             'required level. The suite page shows that average.')
    return '<ul class="reading">' + "".join(f"<li>{point}</li>" for point in points) + "</ul>"


def required_level(scaling):
    ratio = scaling["target"]["required_ratio"]
    return "the design spectrum" if ratio == 1 else f"{ratio * 100:g} % of the design spectrum"


def softer_periods(scaling):
    softer = scaling.get("cracked_period_s")
    return "" if not softer else (" · with cracked sections " + " · ".join(f"{axis.upper()} {period:.3f} s" for axis, period in softer.items())
                                  + ", which the end of the range covers as well")


def scaling_section(report):
    scaling = report.get("spectrum_scaling")
    if not scaling:
        return ""
    target = scaling["target"]
    low, high = scaling["period_range_s"]
    periods = " · ".join(f"{axis.upper()} {period:.3f} s" for axis, period in scaling["fundamental_period_s"].items())
    combined = ("X and Y combined as the square root of the sum of their squares" if scaling["combination"] == "srss"
                else "single direction")
    facts = (
        ("Design spectrum", f'SDS {target["sds_g"]:g} g · SD1 {target["sd1_g"]:g} g · TL {target["long_period_s"]:g} s · '
                            f'{target["damping_ratio"] * 100:g} % damping'),
        ("Building period", f"{periods} · the mode that moves the most mass in each direction{softer_periods(scaling)}"),
        ("Scaling range", f'{low:.3f} s to {high:.3f} s · {target["lower_period_factor"]:g} to {target["upper_period_factor"]:g} × '
                          f'building period · {scaling["periods_checked"]} periods checked'),
        ("Rule", f"Record spectrum at or above {required_level(scaling)} · {combined}"),
        ("Scale factor", f'{scaling["factor"]:.4f} · set at {scaling["controlling_period_s"]:.3f} s'),
        ("Independent check", f'{scaling["independent_ratio"]:.4f} of the required level at that period · tolerance '
                              f'{scaling["independent_tolerance"] * 100:g} %'),
    )
    grid = '<dl class="fact-grid">' + "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in facts) + "</dl>"
    return f'''<section class="diagnostics" aria-labelledby="scaling-heading"><h2 id="scaling-heading">Design spectrum scaling</h2>
      <p>One factor multiplies the whole record. It is the smallest factor that keeps the 5 %-damped spectrum of the record
      at or above {required_level(scaling)} at every period between the two markers.</p>
      <div class="chart-grid"><div class="chart-card" data-chart="scaling"></div></div>
      <div class="panel padded">{grid}</div>{site_section(target)}</section>'''


def weight_basis(block):
    text = f'{block["gravity_load_factor"]:g} × floor weight'
    return f"dead, live and roof loads of the design, at least {text}" if block.get("includes_live_load") else text


def gravity_verdict(block):
    value = block["largest_stability_coefficient"]["value"]
    small, cap = f'{block["negligible_below"]:.2f}', f'{block["largest_code_limit"]:.2f}'
    if value <= block["negligible_below"]:
        return "within", f"θ is at most {small}", (
            f"ASCE 7-16 §12.8.7 lets P-Δ be left out when θ does not exceed {small}. It is included here all the same, and it "
            "changes this frame only slightly.")
    if value <= block["largest_code_limit"]:
        return "review", f"θ is above {small}", (
            f"P-Δ matters for this frame: above θ = {small} design codes require it, as this analysis includes it. ASCE 7-16 "
            f"also caps θ at 0.5 / (β C<sub>d</sub>), never more than {cap}. Check that cap for your structural system.")
    return "exceeded", f"θ is above {cap}", (
        f"θ = {cap} is the highest value ASCE 7-16 accepts for any structural system. This frame is too flexible for the "
        "weight it carries. Stiffen it before relying on the result.")


def design_verdict(design):
    stability = design["stability"]
    value, limit, small = stability["largest"]["value"], stability["limit"], stability["negligible_below"]
    row = next(row for row in design["conditions"] if row["key"] == "second_order")
    if value > limit:
        return "exceeded", "θ is above its limit", (f"KDS 41 17 00, 7.2.8.2 allows {limit:.3f} for this structural system. The frame has to be stiffened.")
    if not row["met"]:
        return "review", "θ is not complete", "The vertical load in θ leaves a part out: see the open condition under the design values."
    if value <= small:
        return "within", f"θ is at most {small:.2f}", (f"KDS 41 17 00, 7.2.8.2 lets P-Δ be left out when θ does not exceed {small:.2f}. It is included here all the same.")
    return "review", f"θ is above {small:.2f}", (f"P-Δ matters for this frame, and the analysis includes it. The limit for this structural system is {limit:.3f} "
                                                  "(KDS 41 17 00, 7.2.8.2).")


def gravity_section(report):
    block = report.get("p_delta")
    if not block:
        return ""
    softer, design = report.get(cracked_sections.KEY, {}).get("p_delta"), report.get(DESIGN_KEY, {})
    judged = softer is not None and "stability" in design
    shown = softer if judged else block
    largest = shown["largest_stability_coefficient"]
    period, first = report["modes"][0]["period_s"], block["first_order_period_s"][0]
    state, label, verdict = design_verdict(design) if judged else gravity_verdict(block)
    cracks = " · with cracked sections" if judged else ""
    facts = (
        ("Gravity load on the columns", f'{block["total_load_n"] / 1000:,.0f} kN · {weight_basis(block)}'),
        ("First period", f'{period:.3f} s with P-Δ · {first:.3f} s without · {(block["period_ratio"] - 1) * 100:+.2f} %'),
        ("Largest stability coefficient", f'θ = {largest["value"]:.3f} · {escape(largest["story"])} · {largest["axis"].upper()} direction{cracks}'),
        ("Sideways buckling", f'at {shown["critical_load_factor"]:,.1f} × this gravity load{cracks}'),
        ("Method", "Floor weights act on pin-ended struts at every column line, shared by tributary plan area. "
                   "The frame members themselves stay first-order."),
    )
    grid = '<dl class="fact-grid">' + "".join(f"<div><dt>{name}</dt><dd>{value}</dd></div>" for name, value in facts) + "</dl>"
    rows = "".join(
        f'<tr><th scope="row">{escape(row["id"])}</th><td>{row["load_above_n"] / 1000:,.0f}</td>'
        + "".join(f'<td>{row["stability_coefficient"][axis]:.4f}</td>' for axis in GROUND) + "</tr>"
        for row in reversed(shown["stories"]))
    sections = " For the design of a concrete frame θ is taken from the frame with cracked sections, which sways more." if judged else ""
    return f'''<section class="diagnostics" aria-labelledby="gravity-heading"><h2 id="gravity-heading">Gravity and sway stability (P-Δ)</h2>
      <p>The weight above a story acts on its columns while the floors sway, which softens the frame and lengthens its
      periods. The stability coefficient θ = P Δ / (V h) compares that extra push with the lateral force on the story:
      P is the weight above, h the story height, and Δ the first-order drift under lateral forces V in proportion to
      floor mass times height.{sections}</p>
      <p class="drift-summary"><span class="status {state}">{label}</span> {verdict}</p>
      <div class="panel padded">{grid}</div>
      <div class="panel table-scroll" role="region" aria-label="Story stability values" tabindex="0"><table>
        <thead><tr><th scope="col">Story</th><th scope="col">Weight above (kN)</th><th scope="col">θ along X</th>
          <th scope="col">θ along Y</th></tr></thead><tbody>{rows}</tbody></table></div></section>'''


def shared_assumptions(report):
    if "p_delta" in report:
        return ("Linear elastic members with rigid floor diaphragms and fixed column bases. Gravity enters only as the "
                "linearised story P-Δ effect of the floor weights: member bowing (P-δ), axial shortening, yielding, cracking "
                "and foundation flexibility are not modelled, so the result holds only while the structure stays elastic. "
                f"{CRACKED_NOTE if cracked_sections.KEY in report else ''}")
    if report.get("excitation", {}).get("type") == "wind_gust":
        return ("Linear elastic members with rigid floor diaphragms and fixed column bases. Gravity load, second-order (P-Δ) "
                "effects, yielding, cracking and foundation flexibility are not modelled, so the result holds only while the "
                "structure stays elastic. ")
    return ("Linear elastic members with rigid floor diaphragms and fixed column bases. Gravity load and its second-order "
            "(P-Δ) effect were left out of this run. Yielding, cracking and foundation flexibility are not modelled, so "
            f"the result holds only while the structure stays elastic. {CRACKED_NOTE if cracked_sections.KEY in report else ''}")


def assumptions(report, sample):
    shared = shared_assumptions(report)
    if report["excitation"]["type"] == "wind_gust":
        text = ("Every story load follows the squared ratio of wind speed to its record mean, with all floors gusting "
                "together. This overstates along-wind gust loads on a large building, and it does not capture vortex "
                "shedding, across-wind or torsional buffeting or aerodynamic damping. It does not replace the gust "
                "factor of a design code or a wind tunnel study.")
        note = "The built-in wind record is synthetic and only demonstrates the workflow." if sample else ""
    else:
        text = ("The same horizontal ground acceleration acts under every column; vertical motion and soil–structure "
                "interaction are not included. ")
        if "suite_scaling" in report:
            text += ("One record of a suite is not a design check by itself: design values come from the mean or the largest "
                     "response of the whole suite, combined with gravity loads.")
        elif "spectrum_scaling" in report:
            text += ("This record was scaled on its own until its spectrum covers the required level over the whole range, "
                     "which asks more of one record than a rule applied to the average of several. One scaled record is "
                     "still not a design check: codes ask for several records selected for the site, state their own "
                     "period range and level, and combine the response with gravity loads.")
        else:
            text += ("One record is not a design check: codes ask for several records, selected and scaled to the site "
                     "spectrum, combined with gravity loads.")
        note = "The built-in ground motion is synthetic and only demonstrates the workflow; it is not a design motion." if sample else ""
    return f'<p class="assumptions">{shared}{text}</p>' + (f'<p class="assumptions">{note}</p>' if note else "")


@cache
def sample_hashes():
    paths = [*SEISMIC_RECORDS.values(), *(path for _, paths in SUITE_RECORDS for path in paths.values())]
    return frozenset(sha256(path.read_bytes()).hexdigest() for path in paths)


def uses_sample(report):
    hashes = report["sha256"]
    if report["excitation"]["type"] == "wind_gust":
        return hashes["wind_record"] == sha256(GUST_RECORD.read_bytes()).hexdigest()
    return all(hashes[f"record_{axis}"] in sample_hashes() for axis in report["excitation"]["components"])


def downloads(base, report):
    gust = report["excitation"]["type"] == "wind_gust"
    files = [(RECORD, "Analysis record"), (HISTORY, "Floor time histories")]
    if gust:
        files.append((WIND, "Wind speed record"))
    else:
        if MEMBERS_KEY in report:
            files.append((MEMBER_FILE, "Largest force of every column and beam"))
        files.append((MODEL, "Building model"))
        files += [(GROUND[axis], f"Ground motion {axis.upper()}") for axis in report["excitation"]["components"]]
    joiner = "&" if "?" in base else "?"
    return [(label, f"{base}{joiner}file={filename}", filename.rsplit(".", 1)[1].upper()) for filename, label in files]


def render_history(report, *, heading, context, back, base, digest, extra=""):
    verified = report["verified"]
    gust = report["excitation"]["type"] == "wind_gust"
    badge = (f'<span class="status {"passed" if verified else "review"}">'
             f'{"All verification checks passed" if verified else "Review verification checks"}</span>')
    warning = ""
    if not report["checks"]["time_step_accuracy"]:
        warning = ('<p class="notice" role="status">The analysis time step is too coarse for this record: peak values differ '
                   'from the exact solution by more than the tolerance. Do not rely on these results.</p>')
    joiner = "&" if "?" in base else "?"
    links = "".join(f'<li><a href="{escape(url)}">{label} <span>{kind}</span></a></li>' for label, url, kind in downloads(base, report))
    back_label, back_url = back
    spectrum = "" if gust else '<div class="chart-card" data-chart="spectrum"></div>'
    eyebrow = "OpenSees gust time history" if gust else "OpenSees earthquake time history"
    return f'''
    <nav class="case-nav" aria-label="Case navigation"><a href="{escape(back_url)}">← {escape(back_label)}</a></nav>
    <div class="page-head"><div><p class="eyebrow">{eyebrow}</p><h1>{escape(heading)}</h1>
      <p>{escape(context)}</p></div>{report_actions(badge)}</div>
    {report_sheet(eyebrow, engines(report), RECORD, digest)}
    {warning}
    {metric_tiles(report)}
    {drift_banner(report)}
    <section class="panel padded reading-panel" aria-labelledby="reading-heading"><h2 id="reading-heading">What the result says</h2>
      {reading(report)}</section>
    {frame_stage(base + joiner + "data=1", '<option value="history">Time history</option>')}
    <section class="diagnostics" aria-labelledby="histories-heading"><h2 id="histories-heading">Histories</h2>
      <p class="screen-only">Click any history to move the 3D view to that instant.</p>
      <div class="chart-grid"><div class="chart-card" data-chart="excitation"></div>
        <div class="chart-card" data-chart="shear"></div><div class="chart-card" data-chart="acceleration"></div>{spectrum}</div></section>
    {scaling_section(report)}
    {workspace_floor_weight.section(report)}
    <section class="diagnostics" aria-labelledby="stories-heading"><h2 id="stories-heading">Story response</h2>
      <p>Largest magnitudes during the record; the analysis record keeps each sign and time. Displacements are at the floor mass centre{"" if gust else ", relative to the ground"};
      drift is the largest value at any plan edge, so floor rotation is included. Story shear is the force the columns
      of that story carry{", including the P-Δ shear of the weight above" if "p_delta" in report else ""}.</p>{story_table(report)}</section>
    {history_section(report)}
    {gravity_section(report)}
    <section class="diagnostics" aria-labelledby="modes-heading"><h2 id="modes-heading">Vibration modes</h2>{mode_table(report)}</section>
    <section class="diagnostics" aria-labelledby="checks-heading"><h2 id="checks-heading">Verification</h2>
      <p>Every run is solved three ways: by OpenSees, by an independent Newmark solution of the floor model, and by the
      exact solution for a record that varies linearly between samples.</p>{check_grid(report)}</section>
    <section class="diagnostics" aria-labelledby="model-heading"><h2 id="model-heading">Model and assumptions</h2>
      <div class="panel padded">{model_facts(report)}{assumptions(report, uses_sample(report))}</div></section>
    <section class="exports" aria-labelledby="history-files"><h2 id="history-files">Analysis files</h2><ul>{links}</ul></section>
    {extra}
    <script src="{static_url("viewport.js")}" defer></script><script src="{static_url("charts.js")}" defer></script>
    <script src="{static_url("frame-view.js")}" defer></script>'''


def history_context(report):
    frame = report["frame"]
    shape = f'{len(frame["column_lines_x_m"]) - 1} × {len(frame["column_lines_y_m"]) - 1} bays · {len(report["levels"])} stories'
    excitation = report["excitation"]
    if excitation["type"] == "wind_gust":
        return (f'{shape} · wind from {report["wind_from_deg"]:g}° · {excitation["mean_speed_m_s"]:.1f} m/s mean · '
                f'{excitation["duration_s"]:g} s record')
    parts = " and ".join(f'{c["peak_ground_acceleration_g"]:.3f} g along {axis.upper()}' for axis, c in excitation["components"].items())
    return f'{shape} · {parts} · {excitation["duration_s"]:g} s record'
