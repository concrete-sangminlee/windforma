"""Present the design values KDS 41 17 00:2022 takes from an elastic record suite or response spectrum result."""

from html import escape

from . import building_checks, cracked_sections
from .accidental_torsion import KEY as TORSION_KEY
from .load_combinations import WEIGHT_TOLERANCE
from .member_forces import KEY as MEMBERS_KEY
from .seismic_design import AMPLIFIED_CATEGORIES, CATEGORY_KEY, KEY, RESPONSE_SPECTRUM, TIME_HISTORY
from .site_spectrum import MAP_FLOOR, SHORT_PERIOD_AMPLIFICATION, SITE_KEY, STIFF_DEEP, UNCLEAR_DEPTH
from .workspace_frame import bar
from .workspace_shell import icon


DESIGN_FILE = "design-values.csv"
EQUATIONS = {
    "7.2-2": "the plateau of the design spectrum, Eq. (7.2-2)",
    "7.2-3": "the falling branch of the design spectrum, Eq. (7.2-3)",
    "7.2-4": "the long-period branch of the design spectrum, Eq. (7.2-4)",
    "7.2-5": "the lower bound of Eq. (7.2-5)",
}
RULES = {"mean": "mean of the peaks", "largest": "largest peak"}
COMBINATIONS = {"cqc": "complete quadratic combination (CQC)", "srss": "square root of the sum of squares (SRSS)"}
ZONE_NAMES = {"1": "I", "2": "II"}
SITE_NAMES = {"s1": "rock", "s2": "shallow, stiff soil", "s3": "shallow, soft soil", "s4": "deep, stiff soil",
              "s5": "deep, soft soil"}


def spectral(block):
    return block.get("method", TIME_HISTORY) == RESPONSE_SPECTRUM


def kilo(value):
    return f"{value / 1000:,.0f}"


def drift_state(block):
    if not block["drift"]["within"]:
        return "exceeded"
    return "review" if open_conditions(block) else "within"


def drift_label(block):
    if not block["drift"]["within"]:
        return "Above the KDS allowable drift"
    count = open_conditions(block)
    if not count:
        return "Within the KDS allowable drift"
    return f'Not a design check yet: {count} condition{"s" if count != 1 else ""} of KDS open'


def design_banner(summary):
    block = summary.get(KEY)
    if not block:
        return ""
    governing = block["drift"]["governing"]
    allowable = block["drift"]["allowable_ratio"]
    shears = " · ".join(f'{axis.upper()} {kilo(direction["design_base_shear_n"])} kN'
                        for axis, direction in block["directions"].items())
    waiting = (f' <a class="screen-only" href="#design-conditions">See what is open</a>.' if drift_state(block) == "review" else "")
    return (f'<p class="drift-summary"><span class="status {drift_state(block)}">{drift_label(block)}</span> Design story drift '
            f'{governing["design_drift_ratio"] * 100:.3f} % in {escape(governing["id"])} {governing["axis"].upper()}, '
            f'{governing["design_drift_ratio"] / allowable * 100:.1f} % of the {allowable * 100:g} % allowed · design base shear '
            f'{shears}. <a class="screen-only" href="#design-heading">How these follow from the elastic response</a>{waiting}</p>')


def design_reading(block):
    system, grade = block["system"], block["seismic_class"]
    force, displacement = block["force_factor"], block["displacement_factor"]
    governing = block["drift"]["governing"]
    allowable = block["drift"]["allowable_ratio"]
    points = [
        f'The frame is taken as a <strong>{escape(system["name"].lower())}</strong> (R = {system["response_modification"]:g}, '
        f'C<sub>d</sub> = {system["deflection_amplification"]:g}) in <strong>seismic class {escape(grade["name"])}</strong> '
        f'(I<sub>E</sub> = {grade["importance_factor"]:g}). Elastic forces are multiplied by I<sub>E</sub> / R = '
        f'<strong>{force:.3g}</strong> and elastic displacements by C<sub>d</sub> / R = <strong>{displacement:.3g}</strong>.',
    ]
    for axis, direction in block["directions"].items():
        elastic, reduced, static = (direction[key] for key in ("elastic_base_shear_n", "reduced_base_shear_n", "static_base_shear_n"))
        floor = block["base_shear_share"] * static
        if direction["correction_factor"] > 1:
            points.append(
                f'Along {axis.upper()} the elastic base shear of {kilo(elastic)} kN becomes {kilo(reduced)} kN. That is below '
                f'{block["base_shear_share"] * 100:g} % of the equivalent static base shear, {kilo(floor)} kN, so every force along '
                f'{axis.upper()} is raised by C<sub>m</sub> = {direction["correction_factor"]:.3f}. The design base shear is '
                f'<strong>{kilo(direction["design_base_shear_n"])} kN</strong>.')
        else:
            points.append(
                f'Along {axis.upper()} the elastic base shear of {kilo(elastic)} kN becomes <strong>{kilo(reduced)} kN</strong>. '
                f'That is above {block["base_shear_share"] * 100:g} % of the equivalent static base shear, {kilo(floor)} kN, so the '
                'forces are used as they are.')
    softer = block.get(cracked_sections.KEY)
    stiffness = ""
    if softer:
        stiffness = (f' Concrete cracks as it bends, so the sway is taken from the frame with {softer["column_inertia_share"] * 100:g} % of the '
                     f'bending stiffness of the columns and {softer["beam_inertia_share"] * 100:g} % of that of the beams, as KDS asks (§7.3.2 (1)); '
                     f'without cracks it would be {softer["uncracked"] * 100:.3f} %.')
    verdict = ("within the allowable drift" if block["drift"]["within"]
               else "above the allowable drift: stiffen the frame before relying on the design")
    points.append(
        f'The design story drift is largest in {escape(governing["id"])} along {governing["axis"].upper()}: '
        f'<strong>{governing["design_drift_ratio"] * 100:.3f} %</strong> of the story height'
        f'{", accidental torsion included" if TORSION_KEY in block else ""}, against {allowable * 100:g} % '
        f'allowed for seismic class {escape(grade["name"])}. That is {verdict}.{stiffness} C<sub>m</sub> does not apply to drift.')
    return '<ul class="reading">' + "".join(f"<li>{point}</li>" for point in points) + "</ul>"


def design_facts(block):
    system, grade = block["system"], block["seismic_class"]
    facts = [
        ("Structural system", f'{escape(system["name"])} · Table 6.2-1 row {system["row"]} · R {system["response_modification"]:g} · '
                              f'C<sub>d</sub> {system["deflection_amplification"]:g}'),
        ("Seismic class", f'{escape(grade["name"])} · I<sub>E</sub> {grade["importance_factor"]:g} · allowable story drift '
                          f'{grade["allowable_drift_ratio"]:.3f} h<sub>sx</sub>'),
        ("Effective weight W", f'{kilo(block["effective_weight_n"])} kN · the floor masses of the model × g'),
        ("Approximate period T<sub>a</sub>", f'{block["approximate_period_s"]:.3f} s · {system["period_coefficient"]:g} × '
                                             f'{block["height_m"]:g}<sup>{system["period_exponent"]:g}</sup> · Eq. (7.2-6)'),
        ("Longest period for the static base shear", f'C<sub>u</sub> T<sub>a</sub> = {block["period_limit_coefficient"]:.3g} × '
                                                     f'{block["approximate_period_s"]:.3f} = {block["period_limit_s"]:.3f} s'),
        (("Response combined from the modes", f'{COMBINATIONS[block["combination"]]} of {block["mode_count"]} modes')
         if spectral(block) else
         ("Response taken from the suite", f'{RULES[block["statistic"]]} of {block["record_count"]} records')),
    ]
    category = block.get(CATEGORY_KEY)
    if category:
        facts.insert(2, ("Seismic design category", f'{category["governing"]} · S<sub>DS</sub> gives {category["short_period"]} by '
                                                    f'Table 5.2-1 and S<sub>D1</sub> gives {category["one_second"]} by Table 5.2-2; '
                                                    'the higher one applies (§5.2)'))
    softer = block.get(cracked_sections.KEY)
    if softer:
        facts.append(("Period with cracked sections", " · ".join(f'{axis.upper()} {value:.3f} s' for axis, value in
                                                                 softer["fundamental_period_s"].items()) + " · for drift and sway stability only"))
    stability = block.get("stability")
    if stability:
        largest = stability["largest"]
        facts.append(("Stability coefficient θ", f'{largest["value"]:.3f} in {escape(largest["story"])} {largest["axis"].upper()} · '
                                                 f'Eq. (7.2-14) · at most {stability["limit"]:.3f} by Eq. (7.2-15) with β = 1'))
    return '<dl class="fact-grid">' + "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in facts) + "</dl>"


def direction_table(block):
    directions = block["directions"]
    share = block["base_shear_share"]
    steps = (
        ("Period of the analysis model T (s)", lambda row: f'{row["computed_period_s"]:.3f}'),
        ("Period for the static base shear (s)",
         lambda row: f'{row["design_period_s"]:.3f}' + (" · limited to C<sub>u</sub> T<sub>a</sub>" if row["period_limited"] else "")),
        ("Seismic response coefficient C<sub>s</sub>",
         lambda row: f'{row["seismic_response_coefficient"]:.4f} · Eq. ({row["governing_equation"]})'),
        ("Equivalent static base shear V = C<sub>s</sub> W (kN)", lambda row: kilo(row["static_base_shear_n"])),
        (f'Elastic base shear of the {"combined modes" if spectral(block) else "suite"}, floor forces (kN)',
         lambda row: kilo(row["elastic_base_shear_n"])),
        (f'Reduced base shear V<sub>t</sub> = elastic × I<sub>E</sub> / R (kN)', lambda row: kilo(row["reduced_base_shear_n"])),
        (f'{share * 100:g} % of V (kN)', lambda row: kilo(share * row["static_base_shear_n"])),
        (f'Correction factor C<sub>m</sub> = {share:g} V / V<sub>t</sub>, at least 1', lambda row: f'{row["correction_factor"]:.3f}'),
        ("Design base shear (kN)", lambda row: kilo(row["design_base_shear_n"])),
        ("Design overturning moment at the base (kN·m)", lambda row: kilo(row["design_overturning_moment_nm"])),
    )
    rows = "".join(('<tr class="is-result">' if label.startswith("Design base shear") else "<tr>") + f'<th scope="row">{label}</th>'
                   + "".join(f"<td>{cell(row)}</td>" for row in directions.values()) + "</tr>" for label, cell in steps)
    heads = "".join(f'<th scope="col">Along {axis.upper()}</th>' for axis in directions)
    return f'''<div class="panel table-scroll" role="region" aria-label="Design base shear, step by step" tabindex="0">
      <table class="design-steps"><thead><tr><th scope="col">Step</th>{heads}</tr></thead><tbody>{rows}</tbody></table></div>'''


def story_table(block):
    axes = list(block["directions"])
    rows = []
    for level in reversed(block["levels"]):
        cells = [kilo(level["design_story_shear_n"][axis]) for axis in axes]
        cells += [f'{level["design_displacement_m"][axis] * 1000:,.1f}' for axis in axes]
        cells += [f'{level["design_drift_ratio"][axis] * 100:.3f}' for axis in axes]
        percent = max(level["drift_utilization"].values()) * 100
        rows.append(f'<tr><th scope="row">{escape(level["id"])}</th>' + "".join(f"<td>{cell}</td>" for cell in cells)
                    + f'<td><span class="utilization">{bar(percent)}<span>{percent:.1f} %</span></span></td></tr>')
    heads = "".join(f'<th scope="col">{label} {axis.upper()} ({unit})</th>' for label, unit in (
        ("Shear", "kN"), ("Displacement", "mm"), ("Drift", "%")) for axis in axes)
    return f'''<div class="panel table-scroll" role="region" aria-label="Design values of every story" tabindex="0"><table>
      <thead><tr><th scope="col">Story</th>{heads}<th scope="col">Of allowable drift</th></tr></thead>
      <tbody>{"".join(rows)}</tbody></table></div>'''


def condition_text(row, block):
    key, met = row["key"], row["met"]
    pair = len(block.get("directions", ())) == 2
    if key == "modal_mass":
        needed = " and ".join(f'{count} mode{"s" if count != 1 else ""} along {axis.upper()}'
                              for axis, count in row["modes_for_code_ratio"].items())
        least = min(row["mass_ratio"].values()) * 100
        return "Modes included", (f'All {row["mode_count"]} modes of the floor model are combined, which carries {least:.4g} % of the '
                                  f'mass in each direction. KDS asks for at least {row["code_ratio"] * 100:g} % (§7.3.3.1); '
                                  f'{needed} would already reach that.')
    if key == "combination":
        within = f'{row["close_within"] * 100:g} %'
        if row["rule"] == "cqc":
            return "Combination of the modes", ("The modal peaks are combined by CQC, which KDS allows for any spacing of the periods "
                                                f"and asks for when neighbouring periods lie within {within} (§7.3.3.5(1)).")
        if met:
            return "Combination of the modes", ("The modal peaks are combined by SRSS. No two modes that matter in one direction "
                                                f"have periods within {within} of each other, so KDS allows it (§7.3.3.5(1)).")
        return "Combination of the modes", (f"The modal peaks are combined by SRSS, yet two modes that matter in one direction have "
                                            f"periods within {within} of each other. KDS asks for CQC in that case (§7.3.3.5(1)); "
                                            "choose CQC and run again.")
    if key == "spectrum_level":
        scales = " · ".join(f'{axis.upper()} × {value:g}' for axis, value in row["scale"].items())
        return "Level of the spectrum", (f"The design spectrum acts at full size ({scales})." if met else
                                         f"The design spectrum is scaled down ({scales}). Design values need the full design "
                                         "spectrum: set the scale factors to 1 and run again.")
    if key == "scaling_level":
        used, asked = row["required_ratio"] * 100, row["code_ratio"] * 100
        basis = ("1.3 × 90 % for two directions, §7.3.4.1(2)" if pair else "90 % for one direction, §7.3.4.1(3)")
        if met:
            return "Scaling level", (f"The suite is scaled to {used:g} % of the design spectrum. KDS asks for at least {asked:g} % "
                                     f"for amplitude-scaled recorded motions ({basis}).")
        return "Scaling level", (f"The suite is scaled to {used:g} % of the design spectrum. KDS asks for at least {asked:g} % for "
                                 f"amplitude-scaled recorded motions ({basis}). Raise the required level and run again.")
    if key == "scaling_range":
        low, high = row["period_factors"]
        asked = " to ".join(f"{value:g}" for value in row["code_period_factors"])
        return "Scaling range", (f"The spectra are compared from {low:g} to {high:g} times the building period"
                                 + (", which covers" if met else "; KDS asks for") + f" {asked} times (§7.3.4.1(2)).")
    if key == "long_period":
        return "Long-period transition", (f'T<sub>L</sub> = {row["long_period_s"]:g} s'
                                          + (", as KDS sets it." if met else f'; KDS sets {row["code_long_period_s"]:g} s (§7.2.2).'))
    if key == "components_exchanged":
        return "Both orientations", ("Every record was analysed a second time with X and Y exchanged (§7.3.4.1(2))." if met else
                                     "Each record was analysed in one orientation. KDS asks for a second analysis with X and Y "
                                     "exchanged (§7.3.4.1(2)); choose it under Directions of each record.")
    if key == TORSION_KEY:
        twist, category = block[TORSION_KEY], block[CATEGORY_KEY]["governing"]
        worst = twist["largest_ratio"]
        moved = ("The seismic force is moved by 5 % of the plan dimension to either side of the centre of mass; the twist is in "
                 "the story drift and in the torsional moment of every story (§7.2.6.4). The larger end of a floor moves up to "
                 f'{worst["value"]:.3f} times the mean of its two ends')
        if not twist["irregular"]:
            return "Accidental torsion", f"{moved}, not above 1.2: no torsional irregularity (Table 5.3-1, type H-1)."
        dynamic = (f'{"A response spectrum analysis" if spectral(block) else "A linear time history analysis"} is a dynamic '
                   "analysis, which §7.1 accepts for an irregular building in every seismic design category.")
        if twist["amplified"]:
            return "Accidental torsion", (f"{moved}, above 1.2: torsional irregularity H-1 (Table 5.3-1). In seismic design "
                                          f"category {category} the torsional moments carry A<sub>x</sub>, up to "
                                          f'{twist["largest_amplification"]:.3f} (§7.2.6.5), and drift is taken at the plan '
                                          f"edge (§7.2.8.1). {dynamic}")
        return "Accidental torsion", (f"{moved}, above 1.2: torsional irregularity H-1 (Table 5.3-1). A<sub>x</sub> of §7.2.6.5 "
                                      f'belongs to seismic design categories {" and ".join(AMPLIFIED_CATEGORIES)}; this building '
                                      f"is in category {category}. {dynamic}")
    if key == "damping":
        used, asked = row["damping_ratio"] * 100, row["spectrum_damping_ratio"] * 100
        return "Damping", (f"The frame is damped by {used:g} %, no more than the {asked:g} % the design spectrum is made for." if met else
                           f"The frame is damped by {used:g} %, while the design spectrum and the scaling belong to {asked:g} %. More damping "
                           f"makes the drift smaller than the code intends: set the damping to {asked:g} % or less and run again.")
    if key == "both_directions":
        return "Both directions", ("The earthquake acts along X and along Y." if met else
                                   f'The earthquake acts along {row["directions"][0].upper()} only. The frames of the other direction, their beams '
                                   "and the columns they share are not designed for an earthquake. Enter both directions and run again "
                                   "(§8.1.3).")
    if key == "system_height":
        if row["limit_m"] is None:
            return "Height of the system", ("Table 6.2-1 sets no height limit for this system in seismic design category "
                                            f'{row["category"]}.')
        return "Height of the system", (f'Table 6.2-1 allows this system up to {row["limit_m"]:g} m in seismic design category '
                                        f'{row["category"]}; the building is {row["height_m"]:g} m high.'
                                        + ("" if met else " Choose an intermediate or special moment frame, or another system."))
    if key == cracked_sections.KEY:
        return "Cracked sections", ("Drift and sway stability come from the frame with cracked sections: columns with "
                                    f"{cracked_sections.COLUMN_SHARE * 100:g} % and beams with {cracked_sections.BEAM_SHARE * 100:g} % of their bending "
                                    "stiffness (§7.3.2 (1), KDS 14 20 10, 4.3.6 (2)). The forces come from the stiffer frame without cracks, which "
                                    "draws the larger earthquake load (§9.8.1 (1))." if met else
                                    "The sway was calculated without cracks. Run the analysis again.")
    if key == "panel_zones":
        return "Joints of the steel frame", ("Beams and columns run to the centre of every joint, without stiff ends, but the shear deformation of the "
                                             "panel in the joint itself is not modelled. KDS asks to consider it for the drift of a steel moment frame "
                                             "(§7.3.2 (1)): add it, or leave room in the drift.")
    if key == building_checks.MODULUS:
        if row["code_pa"] is None:
            low, high = (value / 1e9 for value in building_checks.USUAL_CONCRETE_PA)
            return "Stiffness of the concrete", (f"Young's modulus is {row['young_pa'] / 1e9:.3g} GPa. " + (
                f"No concrete strength was entered, so Windforma only checks that it lies between {low:g} and {high:g} GPa, as for concrete of 18 to 55 MPa." if met
                else f"Concrete of 18 to 55 MPa has {low:g} to {high:g} GPa. Enter the concrete strength to have the value checked, or leave the field empty."))
        code = row["code_pa"] / 1e9
        return "Stiffness of the concrete", (f"Young's modulus is {row['ratio'] * code:.3g} GPa; KDS 14 20 10, Eq. (4.3-2) gives {code:.1f} GPa for this concrete."
                                             + ("" if met else " A lower value draws too little earthquake load, a higher one gives too little drift: enter "
                                                "the value of the code, or leave the field empty."))
    if key == building_checks.FLOOR_WEIGHT:
        if row.get("heavy"):
            return "Weight of the floors", (f"{', '.join(row['heavy'])}: more than {building_checks.HEAVY_FLOOR_KG_M2 * 9.80665 / 1000:.0f} kN/m², while an ordinary "
                                            "floor weighs 5 to 15. The mass is entered in tonnes, and 1 t weighs 9.8 kN: check it.")
        return "Weight of the floors", ("Every floor weighs at least its own beams and columns with the thinnest slab KDS allows, 90 mm." if met else
                                        f"{', '.join(row['stories'])}: the mass entered is less than that of the beams, the columns and the thinnest slab KDS "
                                        "allows, 90 mm. Every load, force and bar follows from the mass: check it.")
    if key == "solid_sections":
        return "Sections of the steel frame", ("The members are analysed as solid rectangles of the entered size. A rolled H-section of the same outline "
                                               "is several times more flexible, so this drift is not that of a building of rolled sections. Do not use it "
                                               "as a design check.")
    if key == "seismic_weight":
        place, asked, counted = next(((level["id"], asked / 1000, counted / 1000) for level, asked, counted in zip(
            block["levels"], row["asked_n_m2"], row["counted_n_m2"], strict=True) if counted < asked * (1 - WEIGHT_TOLERANCE)), ("", 0.0, 0.0))
        return "Live load and snow in the seismic weight", (
            "The share of stored goods and heavy snow that KDS counts moves with the floors in the earthquake and is left out of the dead "
            "load (§7.2.1)." if met else
            f"KDS counts {asked:.2f} kN/m² of stored goods or snow on story {place} as mass (§7.2.1), but only {counted:.2f} kN/m² of the mass there "
            "is marked as not permanent. Add it to the story masses and give the permanent masses as well.")
    stability = block.get("stability")
    if not met and stability and row.get("weight_acts"):
        return "Sway stability", (f'The stability coefficient θ of §7.2.8.2 is {stability["largest"]["value"]:.3f}, limit {stability["limit"]:.3f}, but it counts the '
                                  "weight of the building only. KDS counts the whole vertical load. Enter the live load of the floors, 0 where there is none, "
                                  "and run again.")
    if not met and stability:
        return "Sway stability", ("The gravity load on the columns is less than the weight of the building itself, so the stability "
                                  "coefficient θ of §7.2.8.2 is too small. Set the gravity load factor to at least 1 and run again.")
    if met:
        carried = stability.get("includes_live_load")
        state = ("P-Δ may be ignored at this size, yet it is included" if stability["largest"]["value"] <= stability["negligible_below"]
                 else "P-Δ has to be considered, and it is included")
        verdict = "" if stability["within"] else " θ is above its limit: the frame has to be stiffened (§7.2.8.2)."
        return "Sway stability", (f'The weight of the building{" with its live load" if carried else ""} acts in the analysis, so the design drift is not amplified again. '
                                  f'The largest θ is {stability["largest"]["value"]:.3f}, limit {stability["limit"]:.3f}; {state}.'
                                  + verdict)
    return "Sway stability", ("P-Δ was left out, so the stability coefficient θ of §7.2.8.2 could not be checked. Include the "
                              "weight of the building and run again.")


def condition_grid(block):
    cells = []
    if not spectral(block):
        count = block["record_count"]
        rule = ("the mean of the peaks may be used" if block["statistic"] == "mean"
                else "the largest peak has to be used; seven or more records allow the mean")
        cells.append((True, "Number of records", f"{count} records: {rule} (§7.3.4.1(1))."))
    for row in block["conditions"]:
        passed = row["met"] and (row["key"] != "second_order" or block["stability"]["within"])
        cells.append((passed, *condition_text(row, block)))
    if outdated(block):
        cells.append((False, "Older calculation", "This result was saved before Windforma checked cracked sections, both directions, the height limit of the "
                                                  "system and the weight of the floors. Its drift can be too small. Run the analysis again."))
    return '<div class="panel"><ul class="condition-list">' + "".join(
        f'<li data-state="{"passed" if passed else "review"}">{icon("check" if passed else "alert", 18)}'
        f'<strong>{label} · {"met" if passed else "open"}</strong><span>{text}</span></li>'
        for passed, label, text in cells) + "</ul></div>"


def base_shear_note(block):
    return ("The base shear compared with the static one is that of the floor forces (Eq. (7.3-9)), without the P-Δ shear that the columns carry on "
            "top; the story shears contain it. ") if "stability" in block else ""


def stability_note(block):
    return ("The stability coefficient of Eq. (7.2-14) uses the sway without P-Δ under the vertical load of the story, load factors 1.0, and is not "
            "divided by I<sub>E</sub>, which is on the safe side. ") if "stability" in block else ""


def open_conditions(block):
    failing = sum(not row["met"] for row in block["conditions"]) + ("stability" in block and not block["stability"]["within"])
    return failing + outdated(block)


def outdated(block):
    return not any(row["key"] == "both_directions" for row in block["conditions"])


def design_section(summary):
    block = summary.get(KEY)
    if not block:
        return ""
    count = open_conditions(block)
    conditions = ("All of them are met." if not count else
                  f'{count} of them {"is" if count == 1 else "are"} open: read the design values with that in mind.')
    share = f'{block["base_shear_share"] * 100:g} %'
    if spectral(block):
        method = "a response spectrum analysis"
        combined = "Combining the elastic modal peaks first and reducing afterwards gives the same values. "
        rule = (f'''For a response spectrum analysis KDS divides the spectral acceleration of every mode by R / I<sub>E</sub>
      (Eq. (7.3-3)), so every combined force is the elastic one times I<sub>E</sub> / R. Forces are raised where the
      combined base shear falls below {share} of the equivalent static base shear (§7.3.3.5(2)), and drift is judged with
      the displacement C<sub>d</sub> δ<sub>xe</sub> / I<sub>E</sub> of Eq. (7.3-7) against the allowable drift of Table 8.2-1.''')
    else:
        method, combined = "a linear time history", ""
        rule = (f'''For a linear time history KDS multiplies story
      shears and overturning moments by I<sub>E</sub> / R (§7.3.4.2), raises them where the base shear falls below
      {share} of the equivalent static base shear (§7.3.3.5), and judges drift with the
      displacement C<sub>d</sub> δ<sub>xe</sub> / I<sub>E</sub> of Eq. (7.2-13) against the allowable drift of Table 8.2-1.''')
    torsion = TORSION_KEY in block
    members = MEMBERS_KEY in block
    paired = ('The forces of the columns and beams, with the two directions combined by §8.1.3, are under '
              '<a href="#members-heading">Seismic member forces in two directions</a> below. ') if members else ""
    twisted = ("; drift is at the plan edge and contains the accidental torsion, and the torsional moment of every story is "
               'listed under <a href="#torsion-heading">Accidental torsion</a>' if torsion else "")
    return f'''<section class="diagnostics design-values" aria-labelledby="design-heading"><h2 id="design-heading">Design values to {escape(block["code"])}</h2>
      <p>The response above is elastic: it assumes that nothing yields. {rule}</p>
      <div class="panel padded reading-panel">{design_reading(block)}</div>
      {direction_table(block)}
      <p>Every story: the shear for member design, and the displacement and drift after C<sub>d</sub> / R. Displacements
      are at the floor mass centre{twisted}. The bar shows the larger drift of the story as a share of the allowable drift.</p>
      {story_table(block)}
      <h3 id="design-conditions">Conditions KDS attaches to {method}</h3>
      <p>Windforma checks the conditions it can see in the run. {conditions}</p>
      {condition_grid(block)}
      <div class="panel padded">{design_facts(block)}
      <p class="assumptions">{combined}Windforma applies C<sub>m</sub> to the design value of each direction, and takes drift at the
      plan edge that moves most, which is never below the drift at the mass centre that KDS names. Story drift follows
      Eq. ({"7.3-7" if spectral(block) else "7.2-13"}) applied to the reduced elastic displacement{" of the frame with cracked sections" if cracked_sections.KEY in block else ""}, so it is the elastic drift times C<sub>d</sub> / R.
      {base_shear_note(block)}{stability_note(block)}{paired}Not included: {"" if torsion else "accidental torsion, "}{"" if members else "the combination of the two directions for member design, "}the
      other irregularities of Tables 5.3-1 and 5.3-2, among them a weak or a soft story, and member design itself. The vertical
      seismic force (§8.1.4) and the special seismic load with the overstrength factor Ω<sub>0</sub> (§8.1.2.3) apply to
      cantilevers, prestressed members, columns or walls that stop above the ground, and the members that collect
      forces for walls. This frame model has none of them; design them separately if the building has. The approximate period uses the plain formula for moment
      frames, without infill walls. Confirm every factor in the edition you design to.</p></div></section>'''


def cracked_item(report, compared):
    if cracked_sections.CHECK not in report["checks"]:
        return []
    return [(cracked_sections.CHECK, "Cracked frame",
             f'The frame with cracked sections passes the same checks as the frame without: OpenSees repeats its vibration modes, its sway under '
             f'gravity, and {compared}. Largest relative difference {report["errors"][cracked_sections.ERROR]:.1e}.')]


def site_label(worked):
    site = worked["site"]
    return f'seismic zone {ZONE_NAMES[site["seismic_zone"]]} · site class {site["site_class"].upper()}'


def site_section(spectrum):
    worked = spectrum.get(SITE_KEY)
    if not worked:
        return ""
    site = worked["site"]
    code, zone_code = escape(worked["code"]), escape(worked["zone_code"])
    acceleration, zone_value = worked["effective_acceleration_g"], worked["zone_acceleration_g"]
    product = f'Z × I = {worked["zone_factor_g"]:g} × {worked["risk_factor"]:.1f} = {zone_value:g} g'
    mapped = site["map_acceleration_g"]
    if mapped is None:
        ground = f'S = {product}'
    elif worked["map_floor_governs"]:
        ground = (f'S = {acceleration:g} g · the map value of {mapped:g} g lies below {MAP_FLOOR * 100:g} % of {product}, '
                  'so that floor applies')
    else:
        ground = (f'S = {acceleration:g} g from the national seismic hazard map · not below {MAP_FLOOR * 100:g} % of '
                  f'{product}, which is {worked["map_floor_g"]:g} g')
    short, one_second = worked["short_period_factor"], worked["one_second_factor"]
    short_text = f'F<sub>a</sub> = {worked["table_short_period_factor"]:g} at S = {acceleration:g} g'
    one_second_text = f'F<sub>v</sub> = {worked["table_one_second_factor"]:g} at S = {acceleration:g} g'
    short_source, one_second_source = f"{code} Table 4.2-1", f"{code} Table 4.2-2"
    if site[UNCLEAR_DEPTH]:
        short_text += f' · × {worked["short_period_adjustment"]:g} for an unclear bedrock depth = {short:g}'
        one_second_text += f' · × {worked["one_second_adjustment"]:g} for an unclear bedrock depth = {one_second:g}'
        short_source += " · §4.2.2(3)"
        one_second_source += " · §4.2.2(3)"
    if site[STIFF_DEEP]:
        one_second_text += (f' · × {worked["one_second_adjustment"]:g} for bedrock deeper than 20 m under soil of 360 m/s or more '
                            f'= {one_second:g}')
        one_second_source += " · §4.2.2(2)"
    rows = (
        ("Seismic zone", f'Zone {ZONE_NAMES[site["seismic_zone"]]} · zone factor Z = {worked["zone_factor_g"]:g} g',
         f"{zone_code} Tables 4.2-1 and 4.2-2", False),
        (f'Effective ground acceleration, {worked["return_period_years"]:,}-year return period', ground,
         f"{code} §3.2 · I from {zone_code} Table 4.2-3", False),
        ("Site class", f'{site["site_class"].upper()} · {SITE_NAMES[site["site_class"]]}', f"{zone_code} Table 4.2-4", False),
        ("Short-period site coefficient", short_text, short_source, False),
        ("One-second site coefficient", one_second_text, one_second_source, False),
        ("Short-period design acceleration",
         f'S<sub>DS</sub> = S × {SHORT_PERIOD_AMPLIFICATION:g} × F<sub>a</sub> × 2/3 = {acceleration:g} × '
         f'{SHORT_PERIOD_AMPLIFICATION:g} × {short:g} × 2/3 = {worked["sds_g"]:.4f} g', f"{code} Eq. (4.2-4)", True),
        ("Design acceleration at one second",
         f'S<sub>D1</sub> = S × F<sub>v</sub> × 2/3 = {acceleration:g} × {one_second:g} × 2/3 = {worked["sd1_g"]:.4f} g',
         f"{code} Eq. (4.2-5)", True),
        ("Corner periods", f'T<sub>0</sub> = 0.2 S<sub>D1</sub> / S<sub>DS</sub> = {worked["rising_period_s"]:.3f} s · '
                           f'T<sub>s</sub> = S<sub>D1</sub> / S<sub>DS</sub> = {worked["corner_period_s"]:.3f} s · '
                           f'T<sub>L</sub> = {worked["long_period_s"]:g} s', f"{code} §4.2.1", False),
    )
    body = "".join(('<tr class="is-result">' if result else "<tr>") + f'<th scope="row">{label}</th><td>{value}</td><td>{source}</td></tr>'
                   for label, value, source, result in rows)
    return f'''<h3 id="site-heading">Where the design spectrum comes from</h3>
      <p>S<sub>DS</sub> and S<sub>D1</sub> were worked out from the seismic zone and the site class. The site class describes
      the ground under the building and is the designer's choice from the ground investigation.</p>
      <div class="panel table-scroll" role="region" aria-label="Design spectrum of the site, step by step" tabindex="0">
      <table class="design-steps site-steps"><thead><tr><th scope="col">Step</th><th scope="col">Value</th><th scope="col">Source</th></tr></thead>
      <tbody>{body}</tbody></table></div>
      <p class="assumptions">Site coefficients between the columns of the tables are interpolated in a straight line, and
      S<sub>DS</sub> and S<sub>D1</sub> carry six significant digits. Where several borings give different coefficients, {code}
      §4.2.3 asks for one representative value for the building: their mean or the least favourable one. The correction for
      basements of §4.2.4 is not applied.</p>'''
