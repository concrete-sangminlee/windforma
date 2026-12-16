# Roadmap

Windforma focuses on building wind engineering from geometry and site inputs to reproducible CFD, code-based pressures and structural loads. The workspace can already open a solved OpenFOAM case, compare surrounding buildings, calculate supported KDS and ASCE wall pressures, and export loads checked for force and moment conservation. [Workspace](workspace.md) · [Wind design](wind-design.md) · [Validation](validation.md)

## 1. First engineering project

- **Delivered.** Wall cladding inputs are editable in the browser, including the wind speed basis, component locations and areas, and coefficient sources. The form and the CLI use the same calculation and exports. [Wind design](wind-design.md#exterior-wall-cladding)
- **Delivered.** The solved tower opens as an editable project with bundled geometry and wind inputs. The browser workflow covers mesh checks, a live view of every solver step with residual and force charts, pressure review and structural export. Interrupted STL meshes can restart in a new case using verified inputs. [Run the tower example](workspace.md#run-the-tower-example)
- The automated browser run checks the reference story report against the CLI and records elapsed preparation, meshing, solving and load transfer times. Measure first-time engineers’ task completion, elapsed time, actions and input failures with their own geometry.

## 2. Design coverage and structural review

- **Delivered.** The KDS flat-roof uplift worksheet covers low-rise enclosed rectangular buildings, single-zone panel footprints, both internal pressure signs and signed component forces. [Worked example and scope](wind-design.md#kds-flat-roof-uplift)
- Extend roof coverage to additional roof geometries and load cases with independent worked examples. Cross-check the ASCE workflow against the adopted text before extending its automatic coefficient coverage.
- Add main-system minimum loads and load combinations with edition-specific equations and traceable controlling cases. Validate the treatment of coupled or simultaneous cases before adding code-based cross-wind, torsional or dynamic design procedures.
- **Delivered.** The OpenSees import checks six signed components per story, base shear and overturning against independently integrated native pressures and OpenFOAM resultants. [Reproduce the structural verification](structural-import.md)
- **Delivered.** Story pressure envelopes identify the sampled wind governing each signed nodal load and link it to the simultaneous loads on all floors. [Review the three-wind tower study](workspace.md#find-governing-winds-by-story)
- Ship an auditable calculation example with each additional supported code procedure.

## 3. Physical validation and performance

- Reproduce at least one reference case with documented geometry, inflow, pressure reference and measurement coordinates. Expand through the AIJ mean-flow and UF pressure-force data already used by the project. Use primary TPU records when access and redistribution terms permit.
- Track facade-level pressure bias, three-grid sensitivity and peak error along with residuals. Keep measured and assumed turbulence input distinct and record the uncertainty of time-window and peak estimates. [TPU benchmark](tpu-validation.md) · [CFD validation](validation.md)
- Benchmark matched project workflows with setup, meshing, solving and export times reported separately. Record hardware, mesh, solver controls and accuracy. Publish a comparison with Fluent or STAR-CCM+ only where a comparable run and its evidence are available. [Performance checks](performance.md)

Paired-probe coherence is available with analytical, synthetic and measured-record checks. The mapped-ground workflow now tests a uniform raster against the scalar wall and a heterogeneous raster against that control. The public pressure benchmark now holds out both shapes and winds, with native fields and same-CPU cost measurements. Four bending modes per axis and signed drift histories are checked independently against a closed-form cantilever and OpenSees using the same pressure case. [Building response](building-response.md) [Pressure benchmark](pressure-benchmark.md) [Ground roughness experiment](ground-roughness.md) [Paired-probe validation](wind-coherence.md#external-checks) [Engineering project comparison](wind-engineering-projects.md)

## Position against commercial software

Windforma does not claim to replace general-purpose structural or CFD suites. Its solvers are OpenFOAM and OpenSees, so raw solver capability and speed are theirs. What Windforma adds is one traceable path from a facade pressure to a story drift, with every number checked against an independent solution and reproducible from the command line.

| Area | Today | Gap to commercial suites | Next step |
| --- | --- | --- | --- |
| Structural model | Regular linear-elastic moment frames with rigid floors | Walls, braces, irregular framing, shells, section libraries and design-code member checks | Braced and wall-frame systems, then a section library |
| Seismic analysis | Linear time history with one or two horizontal components, with the story P-Δ effect of the building weight and a stability coefficient for every story. Suites of 2 to 14 records give the mean or the largest response, scaled to a two-parameter design spectrum by their average on request, and can run every record a second time with its two components exchanged. Response spectrum analysis to the design spectrum of KDS 41 17 00:2022 combines all modes by CQC or SRSS, with every mode checked against OpenSees. For a site in Korea the design spectrum follows from the seismic zone and the site class, shown step by step. For six moment frame systems a suite or a response spectrum analysis states the design story shears, displacements and drifts of KDS 41 17 00:2022 with the conditions of the code. Both include the accidental torsion of §7.2.6.4 with the torsional irregularity check and A<sub>x</sub>. Both also state the seismic force of every column and beam: a response spectrum analysis with the two directions combined by §8.1.3, a suite from the peak of every member in every record, checked against the envelope OpenSees records. With a live load both combine it with dead, live and roof live loads by the strength design combinations of KDS 41 12 00 1.7.1 | Nonlinear hinges and fibres, member P-δ, record selection and spectral matching, wind and snow in the load combinations, pattern live loads and member design | Wind loads in the load combinations, then section checks for the design forces |
| Wind dynamics | Quasi-steady, fully correlated gust loading from a speed record | Spatially correlated buffeting, across-wind and torsional response, code gust-factor procedures | Coherence-weighted story loads using the existing paired-probe analysis |
| CFD | Steady RANS with screened meshes, plus URANS and LES pilots | Automated meshing of arbitrary sites, validated peak pressures, GPU solvers | Peak-pressure validation against wind-tunnel records |
| Interface | Browser and desktop workspace with WebGL 2 views, guided forms and live run monitoring from the solver logs and a live wall-pressure preview during a solve. Time histories, record suites, response spectrum analyses and frame analyses print as calculation reports that name the SHA-256 of their analysis record | Graphical model editing, live velocity-field previews, report builders, multi-user projects | Graphical frame editing and a combined project report |
| Platforms | Linux tested in CI; Windows and macOS through Docker | Signed installers and native solver builds | Packaged desktop installers |

## 4. Open-source release

- **Delivered.** The 0.13.0 preview adds the application shell, the 3D pressure studio, the OpenSees frame analysis and earthquake and gust time histories. [Frame analysis](frame-analysis.md) · [Time history](time-history.md) · [Install and run](install.md)
- The 0.12.0 preview compares saved structural models under matched wind loads, with optional project drift limits, governing component checks, a printable offline report and reproducible JSON. It ships a structural response benchmark, a facade pressure benchmark, mapped ground roughness, paired-probe coherence, offline project pressure reports and a wind-record analyzer alongside the CLI, solved cases, validation evidence and gallery. Version tags build and test the release archives and publish the CLI container. [Releases](https://github.com/concrete-sangminlee/windforma/releases) · [Documentation](index.md)
- Verify clean installation, supported Python versions and the documented OpenFOAM version before each release. Package only data that may be redistributed and identify the sources needed to reproduce the rest.
- Maintain the README, issue forms, contribution guide and repository metadata. Track install and example completion through reproducible feedback, benchmark contributions and public issues.
