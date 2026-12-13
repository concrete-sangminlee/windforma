---
title: Frame analysis
---

# OpenSees frame analysis under CFD story loads

The frame analysis turns the story loads of a solved wind case into structural response. It builds a three-dimensional moment frame in OpenSees, applies the simultaneous story loads, and reports displacement, story drift, vibration modes and member forces. Every analysis repeats seven independent checks before its results are shown.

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
3. Optionally enter a story drift limit in percent, then choose **Run frame analysis**.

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

The page also repeats the four pressure-transfer checks that tie the story loads to the OpenFOAM pressure field. [Pressure load transfer](structural-import.md)

## Command line

```sh
windforma analyze-frame \
  --case runs/my-tower --loads story-loads.csv \
  --schedule node-schedule.csv --model frame-model.json \
  --drift-limit-pct 0.25 > frame-response.json
```

Run `windforma analyze-frame` without arguments to reproduce the bundled tower. `--format history-csv` writes floor histories and `--format member-csv` writes the end forces of every column and beam. `--require-within-limit` exits with status 2 when a story exceeds the drift limit. The workspace stores the command output unchanged, so both routes give byte-identical records for the same inputs on the same computer. Between computers the last digits can differ, and each analysis repeats its checks wherever it runs.

## Assumptions and limits

- Linear elastic prismatic members, rigid floor diaphragms and fixed column bases.
- No gravity load, second-order (P-Δ) effects, cracking or foundation flexibility. The [earthquake time history](time-history.md#gravity-and-the-p-δ-effect) can include P-Δ.
- One steady CFD field supplies the loads. The ramp-and-hold history shows how the frame responds to that load pattern; it is not a gust or resonant wind-load assessment.
- Rectangular solid sections on a regular grid. Walls, braces, setbacks and irregular framing are not modelled.
