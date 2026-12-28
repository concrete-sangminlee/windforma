# Windforma visual tour

Follow the solved 40 m tower from surface pressure to the structural response of four attachment nodes. The first three views use the 45° wind case. The design worksheets, atmospheric examples and pressure benchmark have their own inputs and references. [Download the offline tower](https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-tower.html) · [Start the workspace](user-guide.md#start-the-local-workspace)

## Shake a frame through an earthquake

Choose **Time history → Open the solved example**. The ten-story frame reaches a 0.423% story drift and a base shear of 18.4% of its weight under a synthetic 0.25 g record. Press play, or click a history to move the building to that instant. [Time history guide](time-history.md)

![A ten-story frame in a synthetic earthquake with its drift profile and verification status](images/workspace-time-history.jpg)

## Run seven earthquakes at once

Choose **Time history → Open the solved suite of seven records**. Each thin line is the drift of one record. Their mean, the value design codes ask for with seven or more records, is a 0.409% story drift, while the single worst record gives 0.571%. [Suites of records](time-history.md#run-a-suite-of-records)

![Seven records of one frame: the design values, what the result says and the drift profile of every record with the mean and the largest value](images/workspace-record-suite.jpg)

## From the elastic response to design values

The same suite, read as a reinforced concrete intermediate moment frame in seismic class I of KDS 41 17 00:2022. The elastic base shear of 3,619 kN along X becomes a design base shear of 961 kN, set by 85% of the equivalent static base shear, and the design story drift, accidental torsion included, is 0.395% against 1.5% allowed. The page lists two conditions of the code that this demonstration leaves open. [Design values, step by step](time-history.md#design-values-to-kds-41-17-002022)

![Design values of the bundled suite: what they say, the design base shear step by step and the design values of every story](images/workspace-design-values.jpg)

## Design without a record

Choose **Time history → Open the solved response spectrum analysis**. No earthquake record is needed: the design spectrum states how hard each vibration mode is pushed, and the peaks of all 30 modes are combined. Two modes in each direction already move 90% of the mass. The elastic base shear of 4,019 kN along X becomes a design base shear of 965 kN, and the design story drift, accidental torsion included, is 0.463% against 1.5% allowed. [Response spectrum analysis](time-history.md#response-spectrum-analysis)

![A ten-story frame under a design spectrum: the peak values, the drift and KDS checks, what the result says and the vibration modes placed on the design spectrum](images/workspace-response-spectrum.jpg)

Each dot on the spectrum is a mode. **Animate** in the modes table shows how the frame sways in it, beside the combined drift and shear of every story.

![The first vibration mode of the frame in 3D beside the combined story drift and the combined story shear of each direction](images/workspace-response-spectrum-modes.jpg)

## Accidental torsion

Every response spectrum analysis also moves the seismic force by 5 % of the plan dimension to either side of the centre of mass, as KDS 41 17 00:2022 asks. On a long, narrow plan of 56 m by 7 m the force along Y is moved by 2.8 m, the end of a floor moves 1.225 times the mean of its two ends, and the plan has the torsional irregularity H-1. In seismic design category D the torsional moments are multiplied by A<sub>x</sub>, up to 1.042. [Accidental torsion](time-history.md#accidental-torsion)

![Accidental torsion of a long, narrow plan: the plan with the moved force, the reading and the torsion of every story](images/workspace-accidental-torsion.jpg)

## Member forces in two directions

With design values, a response spectrum analysis also states the seismic force of every column and beam end and combines the two directions as KDS 41 17 00:2022 §8.1.3 asks. In seismic design category D the bundled ten-story frame takes 100 % of one direction plus 30 % of the other: the axial force of a first-story corner column rises from 626 kN to 795 kN. `member-forces.csv` lists every member end with both rules of the code. [Member forces in two directions](time-history.md#member-forces-in-two-directions)

![Seismic member forces of the bundled response spectrum analysis: the reading and the largest design forces of every story](images/workspace-member-forces.jpg)

## Member forces with gravity loads

Enter a live load, and the same analysis puts the floor weight, the live load and the roof live load on the beams by the 45° rule, solves the frame in OpenSees and combines the member forces with the earthquake by the strength design combinations of KDS 41 12 00 1.7.1. In the bundled frame 1.2D + 1.6L + 0.5L<sub>r</sub> sets the largest column compression, 7,127 kN at the centre of the first story, while the combinations with the earthquake set the column moments and the beam end moments. `load-combinations.csv` lists every member. [Member forces with gravity loads](time-history.md#member-forces-with-gravity-loads)

![Member forces with gravity loads of the bundled response spectrum analysis: the reading, the combinations and the largest combined forces of every story](images/workspace-load-combinations.jpg)

## Member forces from seven records

A suite of records with design values states the design force of every column and beam as well. Each record gives a member the largest force it carries at any instant, and OpenSees confirms that peak with its own record of every member. The suite takes the mean of the seven peaks, adds the accidental torsion and reduces the sum by I<sub>E</sub> / R × C<sub>m</sub>: a first-story corner column of the bundled frame gets 972 kN. With a live load the forces are combined with gravity as above. [Member forces from ground motion records](time-history.md#member-forces-from-ground-motion-records)

![Seismic member forces of the bundled suite of seven records: the reading and the largest design forces of every story](images/workspace-suite-member-forces.jpg)

## Beam reinforcement for an earthquake

With the strengths of the concrete and the bars, a response spectrum analysis or a suite of records sizes the steel of every concrete beam for the combinations with the earthquake. The bundled frame is an intermediate moment frame, so the shear takes the earthquake load doubled and every beam keeps the least strengths of KDS 14 20 80, 4.3: the third story needs 2,992 mm² of top steel and 968 mm²/m of stirrups. [Beam reinforcement](time-history.md#beam-reinforcement)

![Beam reinforcement of the bundled response spectrum analysis: the reading, the largest top steel, bottom steel and stirrups of every story with the combination behind each, and the rules of the intermediate moment frame](images/workspace-seismic-beam-design.jpg)

## Column reinforcement

With the number of bars along each column face, the same analyses also size every column for its axial force together with bending in both plan directions. Stories that sway are found with cracked stiffness, and the moments of slender columns are raised. The bundled 700 × 700 mm columns work with the least steel of 1 %, and the hardest-worked uses 74 % of its strength. [Column reinforcement](frame-analysis.md#column-reinforcement)

![Column reinforcement of the bundled response spectrum analysis: the reading, the main bars, ties, stability index, slenderness and raised moments of every story, and the values behind them](images/workspace-column-design.jpg)

## Beam-column joints

Every beam design checks the joints where the beams and the columns cross. The page draws the hardest-worked one with the pull of the beam bars, states how much of its shear strength is used and how much more beam steel it can take, and for an intermediate moment frame compares the columns with the beams. In the bundled frame the inner joint of the second story carries 1,404 kN, 60 % of its strength, and the columns are at least 1.75 times as strong as the beams. [Beam-column joints](frame-analysis.md#beam-column-joints)

![Joint check of the bundled response spectrum analysis: a drawing of the hardest-worked joint with the pull of the beam bars and the shear of the column, the joint shear used, the room for more beam steel and the column to beam strength ratio of every story, and the rules for ties and hooks](images/workspace-joint-design.jpg)

## Bar arrangement

The required steel then becomes bars that can be ordered and placed. The page draws the fullest beam and its column to scale, lists the bars, stirrups and ties of every story, and gives the anchorage and lap lengths. Every section and joint is checked again with the bars as placed. In the bundled frame five D25 bars fit in one layer of a beam, 22 of 120 beams need a second layer, and the hardest-worked joint rises from 60 to 74 %. The page also says how far the added bars reach into the span, which saves 22 % of the main steel of the beams. [Bar arrangement](frame-analysis.md#bar-arrangement)

![Bar arrangement of the bundled response spectrum analysis: beam and column cross-sections to scale with their bars, stirrups and ties, a side view of where the beam bars end, the bars and lengths of every story, and the anchorage and lap lengths](images/workspace-bar-layout.jpg)

## Reinforcement drawings

A plan marks every beam and column, and each mark opens a drawing to scale with its bars, stirrups, lengths and sections. All of them can be downloaded as one DXF file for a CAD program.

![Reinforcement drawing of a beam of the bundled response spectrum analysis: the beam from the side with its stirrups, each group of main bars with its length, and three cross-sections](images/workspace-drawings.jpg)

## Design spectrum of a site in Korea

On the time history form, choose the seismic zone and the site class in place of S<sub>DS</sub> and S<sub>D1</sub>. For seismic zone I on site class S4 the effective ground acceleration is 0.22 g, the site coefficients are 1.36 and 1.96, and the design accelerations 0.4987 g and 0.2875 g. The result page lists every step with its clause in KDS 41 17 00:2022 and KDS 17 10 00:2024. [Design spectrum of a site in Korea](time-history.md#design-spectrum-of-a-site-in-korea)

![The vibration modes on the design spectrum of the site and, under it, every step from the zone factor to SDS and SD1 with the clause it comes from](images/workspace-site-spectrum.jpg)

## Print the calculation report

Choose **Print report** on a result. The page is laid out again for A4 paper or a PDF, with the software versions, the SHA-256 of the analysis record and lines for who prepared and checked it. [What the printed report contains](time-history.md#print-the-calculation-report)

![Print layout of a time history: the report sheet, the peak values, what the result says, the frame at its largest roof movement and the drift profile](images/workspace-print-report.jpg)

## Follow gusting wind

The same CFD story loads rise and fall with a three-minute wind speed record. Roof acceleration, the quantity comfort criteria limit, peaks at 14.6 milli-g. [Gust loading and its limits](time-history.md#gust-time-history-from-cfd-story-loads)

![Wind speed, base shear and roof acceleration histories of the tower in gusting wind](images/workspace-gust-history.jpg)

## Analyze the frame

Ninety columns and 120 beams carry the 45° story loads. Switch between the load history, the static deflection and each vibration mode. [Frame analysis](frame-analysis.md)

![The tower moment frame under CFD story loads with its drift profile and roof displacement history](images/workspace-frame-analysis.jpg)

With a live load and a wind load multiplier, the same page combines the wind forces of every column and beam with the weight they carry. [Member forces with gravity loads](frame-analysis.md#member-forces-with-gravity-loads)

![Member forces with gravity loads of the bundled tower: the reading, the loads, the combinations and the largest combined forces of every story](images/workspace-wind-combinations.jpg)

With the strengths of the concrete and the bars, it also sizes the top steel, the bottom steel and the stirrups of every concrete beam for those combinations. [Beam reinforcement](frame-analysis.md#beam-reinforcement)

![Beam reinforcement of the bundled tower: the reading, the largest top steel, bottom steel and stirrups of every story, and the values behind them](images/workspace-beam-design.jpg)

## Inspect a pressure face

Choose **Target building → Minimum Cp**. The roof marker identifies face 101. Its gauge pressure is −257.54 Pa, and its coordinates take you to data row 102 in the original pressure CSV. [Open the walkthrough](user-guide.md#your-first-result) · [Mobile view](images/workspace-pressure-face-mobile.jpg)

![The roof marker and selected face record in the offline pressure viewer](images/workspace-pressure-face.jpg)

## Transfer the loads

Choose **Open solved example → OpenSees verification**. Compare six signed components at each of four nodes. The support reaction balances the pressure resultants. To explore directionality, the three-wind study also links each governing component back to a complete simultaneous load case. [Structural import](structural-import.md) · [Governing directions](workspace.md#find-governing-winds-by-story)

![OpenSees check with story actions, base shear and overturning](images/workspace-structural-import.jpg)

## Read a signed displacement or drift

Choose **Building response**, select **Global Y** and the **roof** attachment, then switch between displacement and drift. The line is the analytical reference and the circles are OpenSees samples. The time-step table records the coarse-step discrepancy. The load timing, stiffness and masses are prescribed for this example. [Reproduce the transient response](building-response.md)

![The response workspace plots signed drift between 25 and 38 m and compares two time steps](images/tower-response-workspace.png)

For your own solved case, use the **Building response model** form on the story-loads page. The guide shows the editable inputs and a worked 135° case. [Project inputs and response](building-response.md#verify-your-projects-response-in-the-workspace)

To see how changing the section stiffness affects drift, overlay the baseline and candidate histories. [Matched models and signed peak comparison](building-response.md#compare-two-structural-models)

## Review a stiffness change offline

The 45° tower reaches its largest negative Y displacement at 0.66 s in the baseline model and 0.62 s in the stiffer candidate. The report keeps each peak with its own time and puts both axes and their source records in the same file. [Download the report](https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-response-comparison.html) · [Export your own](building-response.md#share-an-offline-comparison)

![45-degree comparison report showing both signed roof peaks, their times and the plotted histories](images/offline-response-comparison.png)

## Find the governing drift interval

In **Project drift check**, each card identifies the interval and global direction that use the greatest share of the entered limit. The table carries both models down to the base. The worked example uses a 0.04% criterion. [Read the drift calculation](building-response.md#check-a-project-drift-limit)

![Baseline and candidate results for the governing 25–38 m interval and eight component checks](images/project-drift-check.png)

## Check a roof panel

The KDS worksheet shows the roof zones and entered panel footprints. Inspect the pressure sign and the controlling panel before downloading the worksheet. For wall cladding, the guide also covers tributary areas and signed envelopes. [Flat-roof uplift](wind-design.md#kds-flat-roof-uplift) · [Wall cladding](wind-design.md#exterior-wall-cladding)

![KDS roof uplift worksheet with panel footprints and signed load results](images/workspace-roof-uplift.jpg)

## Compare a pressure prediction with native CFD

The pressure benchmark holds out four cases with geometry and wind direction both absent from training. Select a case, compare its five surfaces and inspect which predicted coefficients differ most from the native solution. [Dataset, scoring and measured cost](pressure-benchmark.md)

![Facade pressure benchmark workspace with native and predicted surface coefficient comparisons](images/pressure-benchmark-workspace.png)

## Inspect the atmospheric inputs

A uniform ground map and a stepped map use the same empty-domain mesh. Their downstream profiles show how the flow adjusted to the roughness transition. In a separate workflow, synchronized wind records produce frequency-dependent coherence and phase. [Ground maps and profiles](ground-roughness.md) · [Paired wind probes](wind-coherence.md)

![Along-wind profiles from a uniform and a stepped ground roughness distribution](images/ground-roughness-profiles.png)

## More views

| Engineering task | Open the screen | Read the guide |
| --- | --- | --- |
| Set up a tower or import an STL | [Tower setup](images/workspace-tower-setup.jpg) · [Mobile import](images/workspace-setup-mobile.jpg) | [Workspace](workspace.md#run-the-tower-example) |
| Watch a run in progress | [Live run panel](images/workspace-run-monitor.jpg) · [Live pressure](images/workspace-live-pressure.jpg) · [Flow domain](images/workspace-flow-domain.jpg) | [Live panel](workspace.md#watch-a-run-while-it-works) |
| Compare surroundings | [Isolated and surrounded cases](images/workspace-context-comparison.jpg) | [Scene comparison](workspace.md#compare-the-effect-of-surroundings) |
| Inspect design wall pressure | [Wall cladding worksheet](images/workspace-wall-cladding.jpg) | [Design worksheets](wind-design.md) |
| Inspect wind-tunnel evidence | [TPU facade and height bands](images/workspace-tpu-tap-bands.jpg) | [TPU validation](tpu-validation.md) |
| Inspect unsteady forces | [Force spectra](images/workspace-force-diagnostics.jpg) | [Force diagnostics](workspace.md#review-pressure-force-diagnostics) |
| Analyze field measurements | [Wind record](images/workspace-wind-record.jpg) · [Measured coherence](images/workspace-m5-coherence.png) | [Wind record guide](wind-record.md) |

[Documentation index](index.md) · [User guide](user-guide.md) · [Download the engineering preview](https://github.com/concrete-sangminlee/windforma/releases/tag/v0.13.0)
