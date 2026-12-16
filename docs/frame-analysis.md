---
title: Frame analysis
---

# OpenSees frame analysis under CFD story loads

The frame analysis turns the story loads of a solved wind case into structural response. It builds a three-dimensional moment frame in OpenSees, applies the simultaneous story loads, and reports displacement, story drift, vibration modes and member forces. With a live load and a wind load multiplier it also combines the member forces with gravity loads by KDS 41 12 00. Every analysis repeats seven independent checks before its results are shown, and an eighth when gravity loads are combined.

**Scope.** The frame is linear elastic with rigid floors. The CFD loads are mean loads from one steady field, raised in one ramp and held. For gusting wind or earthquakes, continue to the [time history analysis](time-history.md).

![The tower moment frame under CFD story loads with its drift profile and roof displacement history](images/workspace-frame-analysis.jpg)

## Open the solved example

Start the workspace and choose **Frame analysis** in the sidebar. The bundled 40 m tower carries the 45° OpenFOAM story loads on a 2 × 2 bay, ten-story concrete frame with 90 columns and 120 beams.

| Result | Bundled tower |
| --- | --- |
| Base shear | 262.08 kN |
| Overturning moment about the base | 5.675 MN·m |
| First mode | 1.365 s |
| Peak roof displacement | 5.60 mm along X, 5.48 mm along Y |
| Roof peak ÷ static | 1.096 |

Use **Show** to switch between the time history, the static deflection and each vibration mode. **Scale** exaggerates the motion; the factor is always printed beside the slider. Click the roof displacement chart to move the 3D view to that instant.

**Print report** lays the page out for A4 paper or a PDF: a report sheet with the software versions and the SHA-256 of `frame-response.json`, a still of the 3D view, and charts and tables at the width of the paper. [What the printed report contains](time-history.md#print-the-calculation-report)

A vibration mode has no physical sign: the building swings both ways. So that two runs of the same model write the same record, each mode shape is scaled to a largest corner movement of 1 and written with the roof moving in the positive sense of the mode's main axis (X, Y or rotation).

## Analyze your own case

1. Solve an STL case and open its results. Choose **Story loads**, upload a floor schedule and choose **Calculate story loads**.
2. In **OpenSees frame analysis**, enter the column lines in case coordinates, the material and section sizes, the damping and the mass of each floor.
3. Optionally enter a story drift limit in percent, and the live loads and wind load multiplier of the [load combinations](#member-forces-with-gravity-loads), then choose **Run frame analysis**.

Each floor node in the schedule becomes a rigid floor. Columns stand at every crossing of the column lines and beams join neighbouring columns at each floor. The workspace runs up to 1,500 members and 4,000 time steps; the command line accepts up to 6,000 members.

Results and their inputs are saved in the case folder under `frame-analyses/`, named by the SHA-256 of the analysis record. A saved analysis reopens from **Saved frame analyses** on the case page and warns when the pressure case has changed since.

## Checks in every analysis

| Check | Passes when |
| --- | --- |
| Support reactions | Reactions balance the applied story loads |
| Story shear | Column shears in every story equal the load above |
| Rigid floors | Every column top follows its floor |
| Reciprocity | The floor flexibility matrix is symmetric |
| Vibration modes | OpenSees frequencies match the condensed floor model |
| Displacement history | The OpenSees Newmark history matches an independent solution of the condensed model |
| Drift history | Edge drifts match the same independent solution |

An analysis with load combinations adds an eighth check, **Gravity loads**: under the dead, live and roof live load, the columns of every story carry the floor loads above them, and both ends of every beam carry the load on that beam.

The page also repeats the four pressure-transfer checks that tie the story loads to the OpenFOAM pressure field. [Pressure load transfer](structural-import.md)

## Member forces with gravity loads

A column or a beam is designed for the wind together with the weight it carries. Under **Load combinations with gravity (optional)**, enter the live load of the floors, the roof live load and the wind load multiplier, **Design wind load ÷ CFD load**, and tick **Parking or public assembly** where that is the use. Windforma then follows the strength design combinations of KDS 41 12 00, 1.7.1.

| Load | What Windforma puts on the frame |
| --- | --- |
| Dead load D | The floor weight of the model, mass × g, spread evenly over the plan. That weight already holds the beams, the columns and the finishes, so nothing is added to it |
| Live load L | The live load you enter, in kN/m², on every floor below the roof |
| Roof live load L<sub>r</sub> | The roof live load you enter, on the roof |
| Wind load W | The member forces of the frame under the CFD story loads, held at full strength, times the multiplier you enter |

The gravity loads reach the beams and are solved as for an earthquake: [how the floor loads are placed and verified](time-history.md#member-forces-with-gravity-loads).

### The wind load multiplier

The CFD story loads are **mean** loads of one steady field, at the reference wind speed of the case. A design wind load is larger for two reasons: the gusts, and a design wind speed that may differ from the speed of the case. Windforma does not work either out for you. The multiplier you enter is

> gust effect factor of your wind load calculation × (design wind speed ÷ reference speed of the case)²

with the second factor only when the two speeds differ. There is no default: the combinations appear only when you enter both the live load and the multiplier. The factors 1.0 and 0.5 on W in 1.7.1 belong to a wind load at strength level: use the design wind speed that your edition of the code pairs with those factors.

### The combinations

The combinations of 1.7.1 (1) that contain no earthquake, snow, rain or earth pressure:

| Equation | Combination |
| --- | --- |
| (1.7-1) | 1.4D |
| (1.7-2) | 1.2D + 1.6L + 0.5L<sub>r</sub> |
| (1.7-3) | 1.2D + 1.6L<sub>r</sub> + 1.0L |
| (1.7-3) | 1.2D + 1.6L<sub>r</sub> + 0.5W |
| (1.7-4) | 1.2D + 1.0W + 1.0L + 0.5L<sub>r</sub> |
| (1.7-6) | 0.9D + 1.0W |

Equation (1.7-3) takes either the live load or half the wind as its third load, so it appears twice; the record and the CSV name the second form `1.7-3W`. 1.7.1 (2) lets the factor of L in (1.7-3) and (1.7-4) drop to 0.5 for uses with a live load of no more than 5.0 kN/m², other than parking and public assembly. Windforma applies it when the live load is at most 5.0 kN/m² and the box is not ticked. 1.7 (2) asks for every load other than the dead load to be left off where that is worse, so each combination is worked out with each live load and the wind on or off.

The wind keeps its sign. An earthquake shakes both ways, so its force is added in whichever sense is worse; the wind of one CFD case blows from one direction, so its member force acts with the sign the frame gives it, or not at all. The table on the page lists, for every story, the largest column compression, the column tension where a column pulls up, and the largest column moment, column shear, beam end moment, beam midspan moment and beam shear, each with the combination that gives it.

![Member forces with gravity loads of the bundled tower: the reading, the loads, the combinations and the largest combined forces of every story](images/workspace-wind-combinations.jpg)

### The bundled example

The bundled tower uses a live load of 2.5 kN/m², a roof live load of 1.0 kN/m² and a multiplier of 2.0. All three are example values that show the calculation; the multiplier is not a recommendation. The floors weigh 13.83 kN/m² (11.32 kN/m² on the roof) and the live load factor drops to 0.5. The wind blows from 45°, and the axial forces of three first-story columns are, compression negative:

| Column | D | L | L<sub>r</sub> | W | Governing compression |
| --- | --- | --- | --- | --- | --- |
| Corner pushed down, x = −9 m, y = −6.5 m | −1,584 kN | −261 kN | −12 kN | −379 kN | (1.7-4): 1.2 × 1,584 + 379 + 0.5 × 261 + 0.5 × 12 = 2,416 kN |
| Corner lifted, x = 3 m, y = 6.5 m | −1,584 kN | −261 kN | −12 kN | +371 kN | (1.7-2): 1.2 × 1,584 + 1.6 × 261 + 0.5 × 12 = 2,324 kN |
| Centre, x = −3 m, y = 0 | −4,421 kN | −737 kN | −30 kN | +9 kN | (1.7-2): 1.2 × 4,421 + 1.6 × 737 + 0.5 × 30 = 6,500 kN |

The wind pushes one corner column down, and there (1.7-4) passes the gravity combination by 4 %. Under 0.9D + 1.0W the lifted corner keeps 1,425 − 371 = 1,054 kN of compression, so no column of the example goes into tension. The frame feels the wind mostly in bending. In the first seven stories (1.7-4) gives the largest column moment, and in the first six the largest column shear and beam end moment; the gravity combinations set every largest value above that, and the column compression and the beam midspan moment and shear in every story. One beam end shows why the light combination matters. At the inner end of the edge beam along x = 3 m, the dead load gives −90.9 kN·m and the wind +113.4 kN·m: (1.7-2) gives −136 kN·m and (1.7-6) gives 0.9 × −90.9 + 113.4 = +32 kN·m. The moment at that end changes sign, so the beam needs reinforcement for both.

### Files and limits

`load-combinations.csv` on the result page, and `--format combinations-csv` from the command line, list every force of every column and beam: the dead, live and roof live values with their sign, the design wind value, the largest and smallest result of each combination, and the overall largest and smallest with the combination that gives them.

What the combinations do not include:

- **Gusts and resonance.** They enter only through your multiplier. Windforma does not compute a gust effect factor.
- **Other wind directions.** One analysis combines the wind of one CFD case. Run the other directions and give each member the worst of them.
- **Across-wind and torsional wind loads** from vortex shedding, which a mean field does not hold, and the minimum design wind loads of the wind load code.
- Earthquake, snow, rain, earth pressure, temperature and construction loads, and the allowable stress combinations of 1.7.2. The earthquake combinations are part of the [seismic design values](time-history.md#member-forces-with-gravity-loads).
- Pattern live loads that skip spans, which the concrete and steel design codes ask for; member P-δ and the P-Δ effect of the gravity loads, which are solved first-order.
- Member design. Choosing sections and reinforcement for these forces stays with you.

The edition of KDS 41 12 00 was read from a copy of clause 1.7 that names no date: check the combinations against the edition you design to.

## Command line

```sh
windforma analyze-frame \
  --case runs/my-tower --loads story-loads.csv \
  --schedule node-schedule.csv --model frame-model.json \
  --drift-limit-pct 0.25 > frame-response.json
```

Run `windforma analyze-frame --live-load 2.5 --roof-live-load 1 --wind-load-multiplier 2` to reproduce the bundled tower; without the three options it runs the same frame without load combinations. `--live-load` and `--wind-load-multiplier` go together, `--roof-live-load` defaults to zero and `--parking-or-assembly` keeps the factor of L at 1.0. `--format history-csv` writes floor histories, `--format member-csv` writes the end forces of every column and beam and `--format combinations-csv` writes their load combinations. `--require-within-limit` exits with status 2 when a story exceeds the drift limit. The workspace stores the command output unchanged, so both routes give byte-identical records for the same inputs on the same computer. Between computers the last digits can differ, and each analysis repeats its checks wherever it runs.

## Assumptions and limits

- Linear elastic prismatic members, rigid floor diaphragms and fixed column bases.
- Gravity load enters only the [load combinations](#member-forces-with-gravity-loads); the wind response itself is solved without it. No second-order (P-Δ) effects, cracking or foundation flexibility. The [earthquake time history](time-history.md#gravity-and-the-p-δ-effect) can include P-Δ.
- One steady CFD field supplies the loads. The ramp-and-hold history shows how the frame responds to that load pattern; it is not a gust or resonant wind-load assessment.
- Rectangular solid sections on a regular grid. Walls, braces, setbacks and irregular framing are not modelled.
