# Changelog

## 0.13.0 engineering preview

- Run an earthquake time history in four guided steps: describe the building and frame, choose the built-in sample or upload PEER AT2 or CSV records, and read peak drift, base shear and floor acceleration with a response spectrum. Every run is checked against an independent Newmark solution and the exact solution for the record. [Guide and assumptions](docs/time-history.md)
- Include the weight of the building in an earthquake time history. The P-Δ effect is on by default: floor weights act on the swaying columns, each story reports its stability coefficient θ, and the result states the period with and without gravity and the load at which the frame would buckle sideways. An independent geometric stiffness confirms the OpenSees model in every run. [Model, checks and limits](docs/time-history.md#gravity-and-the-p-δ-effect)
- Scale a ground motion to a design spectrum. Enter S<sub>DS</sub>, S<sub>D1</sub> and T<sub>L</sub>, and Windforma finds the smallest factor that keeps the 5 %-damped spectrum of the record, or the SRSS of two directions, at or above the required level across the period range around the building period. An independent oscillator confirms the factor in every run. [Scaling and code values](docs/time-history.md#scale-a-record-to-a-design-spectrum)
- Run a suite of earthquake records in one go. Choose the built-in suite of seven records or upload 2 to 14 of your own. The result takes the mean of the peak responses with seven or more records and the largest with fewer, draws the drift profile of every record, and opens each record with its full history. A design spectrum scales the average of the suite, and independent oscillators confirm it in every run. [Suites and their design value](docs/time-history.md#run-a-suite-of-records)
- Run every record of a suite a second time with its X and Y components exchanged, as KDS 41 17 00:2022 §7.3.4.1 asks for a three-dimensional analysis. Each record then counts with the larger of its two peaks, both runs stay available, and one scale factor serves both. [Exchange the two directions](docs/time-history.md#exchange-the-two-directions)
- Turn the elastic response of a suite into the design values of KDS 41 17 00:2022. Choose one of six moment frame systems and the seismic class, and the result states the design story shears and overturning moments (× I<sub>E</sub> / R, raised to 85 % of the equivalent static base shear where they fall below it), the design displacements and story drifts (× C<sub>d</sub> / R) against the allowable drift, and the stability coefficient. Every step is shown with its clause, the conditions of the code are listed as met or open, and `design-values.csv` and `--format design-csv` export the story values. [Design values, readings and limits](docs/time-history.md#design-values-to-kds-41-17-002022)
- Run a response spectrum analysis when no earthquake record is at hand. Choose **No record: design spectrum only**, enter S<sub>DS</sub>, S<sub>D1</sub> and T<sub>L</sub>, and Windforma reads the design spectrum of KDS 41 17 00:2022 at the period of every vibration mode and combines the modal peaks by CQC: story drift at the plan edges, story shear, base shear and overturning moment, with P-Δ when the weight of the building is included. The page draws the modes on the spectrum, animates each mode in 3D and states KDS design values on request. OpenSees, loaded with the inertia forces of one mode at a time, confirms the modal solution in every run. `analyze-response-spectrum` does the same from the command line, with SRSS as an option. [Response spectrum analysis](docs/time-history.md#response-spectrum-analysis)
- Let Windforma work out the design spectrum of a site in Korea. Choose the seismic zone and the site class instead of entering S<sub>DS</sub> and S<sub>D1</sub>, and the zone factor, the effective ground acceleration, the site coefficients F<sub>a</sub> and F<sub>v</sub> and the two design accelerations follow from KDS 41 17 00:2022 and KDS 17 10 00:2024. The form shows the values as you choose, the result page lists every step with its clause, and the record keeps the worksheet. It serves a response spectrum analysis and the scaling of a record or a suite alike; `--seismic-zone` and `--site-class` do the same from the command line, and `design-spectrum` prints the worksheet alone. Site class S6 and ground accelerations beyond the tables are refused. [Design spectrum of a site in Korea](docs/time-history.md#design-spectrum-of-a-site-in-korea)
- Add the accidental torsion of KDS 41 17 00:2022 to every response spectrum analysis and every suite of records. The seismic force is moved by 5 % of the plan dimension to either side of the centre of mass (§7.2.6.4): each story gets its torsional moment, and the twist is in the story drift at the plan edges. The page draws the plan with the moved force and lists, for every story, the displacement ratio of the torsional irregularity check H-1 (Table 5.3-1) and the amplification A<sub>x</sub> of Eq. (7.2-11). With design values Windforma works out the seismic design category (§5.2) and, for an irregular plan in category C or D, multiplies the torsional moments by A<sub>x</sub>. OpenSees, loaded with the story forces and with the torsional moments, confirms the displacements, rotations, story shears and story torques in every run. A suite applies the torsion to its design story shears and adds the twist to its design drift; its drift charts keep the records alone. [Accidental torsion](docs/time-history.md#accidental-torsion)
- State the seismic force of every column and beam in a response spectrum analysis with design values, and combine the two directions as KDS 41 17 00:2022 §8.1.3 asks: each direction on its own in seismic design categories A to C, and in category D 100 % of one direction plus 30 % of the other, with the SRSS of the two alongside. Forces include the accidental torsion and are reduced by I<sub>E</sub> / R × C<sub>m</sub> like the story shears. The page lists the largest forces of every story and how much the combination adds; `member-forces.csv` and `--format members-csv` list every member end. In every mode and every torsion case the column forces of each story are checked to balance the floor forces above in shear, torque and overturning. [Member forces in two directions](docs/time-history.md#member-forces-in-two-directions)
- Combine the member forces of a response spectrum analysis with gravity loads. Enter the live load and the roof live load, and Windforma spreads the floor weight and both live loads over the beams by the 45° rule, solves the frame under each in OpenSees, and combines the forces with the seismic design forces by KDS 41 12 00 1.7.1: 1.4D, 1.2D + 1.6L + 0.5L<sub>r</sub>, 1.2D + 1.6L<sub>r</sub> + 1.0L, 1.2D + 1.0E + 1.0L and 0.9D + 1.0E, with the factor of L reduced to 0.5 where 1.7.1 (2) allows and every live load also left off where that is worse. The page lists for every story the largest column compression, column tension, moments and shears and the beam end and midspan moments, each with its combination; `load-combinations.csv` and `--format combinations-csv` list every member. Under every load the columns of each story are checked to carry the floor loads above, and every beam its own load. Beam member forces now include the midspan moment. [Member forces with gravity loads](docs/time-history.md#member-forces-with-gravity-loads)
- Print a result as a calculation report. **Print report** lays a time history, a record suite, a response spectrum analysis or a frame analysis out for A4 paper or a PDF: a report sheet with the software versions, the SHA-256 of the analysis record and lines for who prepared and checked it, a still of the 3D view, charts drawn at the width of the paper, tables that fit the page, and page numbers. [What the printed report contains](docs/time-history.md#print-the-calculation-report)
- Let the time step settle itself. Before OpenSees runs, an independent solution and the exact solution are compared, and the step is halved until their peaks agree within 2 %. A demanding record therefore no longer fails the time step check at the first attempt. [How the time step is chosen](docs/time-history.md#how-each-run-is-verified)
- Let verified CFD story loads rise and fall with a wind speed record. The gust time history starts from static equilibrium and reports the mean, standard deviation and peak of the roof response. [Gust loading](docs/time-history.md#gust-time-history-from-cfd-story-loads)
- Apply simultaneous CFD story loads to a three-dimensional OpenSees moment frame with rigid floors. Review displacement, drift against a limit, vibration modes and member forces, with seven checks repeated in every analysis. [Frame analysis](docs/frame-analysis.md)
- Work in a redesigned application: a sidebar and command palette, light and dark themes, a WebGL 2 pressure studio with face picking, and animated 3D frame views. `windforma app` opens it in a desktop window or the browser on Windows, macOS and Linux. [Install and run](docs/install.md)
- Watch every run while it works. Meshes, solves and direction studies show their OpenFOAM steps, the time left, and live residual, force and cell-count charts read from the solver logs. A pill in the top bar follows the run from any page, and OpenSees time histories count their time steps in a progress sheet. [What each reading means](docs/workspace.md#watch-a-run-while-it-works)
- See the wall pressure settle during a solve. The 3D view colours the building with the pressure at a recent iteration, labelled as unconverged, and the checked result replaces it when the run ends. Sampling leaves the solution unchanged and its files are removed afterwards. [How to read it](docs/workspace.md#watch-the-pressure-settle)
- Turn on **Flow domain** in the 3D view to see the modelled box of air around the building, with its inlet and outlet faces, before you run. [Flow domain](docs/workspace.md#see-the-flow-domain-before-you-run)
- Start OpenFOAM through a built-in Docker launcher when no native install is found, and see detected solvers and versions under **Solvers and setup**.
- `analyze-frame`, `analyze-ground-motion`, `analyze-ground-motion-suite`, `analyze-response-spectrum` and `analyze-gust` reproduce every workspace analysis byte for byte from the command line on the same computer. The bundled examples are now the unchanged output of those commands, and every mode shape is written with the roof moving in the positive sense of its main axis, so the sign no longer depends on the eigenvalue solver.

## 0.12.0 engineering preview

- Enter a drift limit in percent to check a pair of models across every attachment and horizontal component. Inspect the governing interval for each model, preserve the criterion in the offline report and JSON, or gate the candidate from the CLI. [Methods and worked 45° case](docs/building-response.md#check-a-project-drift-limit)

## 0.11.0 engineering preview

- Share the selected structural response chart, both bending planes, model inputs and original source records in one printable HTML file. Export from the workspace or the base CLI and open the worked 45° example offline. [Report guide and download](docs/building-response.md#share-an-offline-comparison)

## 0.10.0 engineering preview

- Copy a saved structural model, vary its properties and compare OpenSees displacement and drift under matched loads. Reproduce the browser comparison offline using two verification records and the base CLI. [Guide and worked stiffness change](docs/building-response.md#compare-two-structural-models)

## 0.9.0 engineering preview

- Calculate static and transient response directly from a screened project's simultaneous pressure loads. Enter stiffness, mass, damping and timing in the browser, review both bending axes, and reopen or export the saved calculation. [Project walkthrough](docs/building-response.md#verify-your-projects-response-in-the-workspace)

## 0.8.0 engineering preview

- Trace a simultaneous tower pressure case to static and transient response. Compare four bending frequencies per axis, signed displacements and node-to-node drift against an independently assembled OpenSees frame. Explore the recorded histories in the workspace or rerun the pressure-verified calculation from the release ZIP. [Guide and results](docs/building-response.md)

## 0.7.0 engineering preview

- Explore a redistributable facade pressure benchmark in the workspace and score custom predictions from the CLI. The fixed holdout contains previously unseen building geometries and wind directions. Raw native faces, signed errors and same-hardware process measurements ship with the wheel. [Guide](docs/pressure-benchmark.md)

## 0.6.0 engineering preview

- Assign georeferenced roughness lengths to native ground faces in an empty-domain OpenFOAM run. Inspect sampled coverage in the workspace and download the source raster and face mapping.
- Reproduce scalar, uniform-raster and stepped-terrain controls. Probe comparisons verify the solved terrain fingerprints and report signed changes in along-wind speed, k and ε. [Ground roughness study](docs/ground-roughness.md)

## 0.5.0 engineering preview

- Compare synchronized wind probes in the browser or CLI. Inspect frequency, signed co-coherence, quadrature, magnitude squared and phase. Export every bin and the analysis settings. [Paired-probe guide](docs/wind-coherence.md)
- Reproduce independent spectral checks on measured NWTC M5 data and a 10 Hz synthetic wind field. [External comparisons](docs/wind-coherence.md#external-checks)

## 0.4.0 engineering preview

- Export a solved steady STL case or study direction as an offline HTML report with original pressure CSVs, numerical screening, prescribed wind inputs and per-surface pressure resultants. [User guide](docs/user-guide.md#share-a-pressure-report)
- Analyze a uniformly sampled longitudinal wind record in the browser or CLI. Recover turbulence intensity, integral time and length, and a moving-average maximum with its source window. [Wind record example](docs/wind-record.md)
- Review ten related open-source projects and the evidence needed for future extensions. [Comparison](docs/wind-engineering-projects.md)

## 0.3.0 engineering preview

- Open the bundled tower pressure viewer offline from a single HTML file with both original surface pressure tables. [Download the interactive example](https://github.com/concrete-sangminlee/windforma/releases/download/v0.3.0/windforma-tower.html)
- Locate the minimum and maximum surface Cp on steady STL cases. The viewer marks the face and links its coordinates and gauge pressure to the corresponding row in the original pressure CSV. [Example](docs/workspace.md#locate-the-minimum-or-maximum-surface-cp)

## 0.2.0 engineering preview

- Start with a solved, 40 m tower in the browser. Inspect native pressure samples, compare the effect of surroundings and rerun the example in OpenFOAM v2512.
- Follow each signed story extreme to a complete structural load case. The bundled 45°, 135° and 270° cases passed numerical screening and independent OpenSees checks.
- Calculate supported KDS and ASCE wall pressures and KDS flat-roof uplift using traceable worksheets with downloadable inputs and results.
- Review published benchmark scope for AIJ mean flow, TPU facade pressures and UF unsteady forces. The validation guide includes measured discrepancies and reproduction commands.
- Windforma adopts Apache License 2.0. The wheel and source archive include the historical MIT notice.

[Download the engineering preview](https://github.com/concrete-sangminlee/windforma/releases/tag/v0.2.0) · [Validation evidence](docs/validation.md) · [License](LICENSE)
