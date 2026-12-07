---
title: Windforma
---

# Building wind engineering with Windforma

![Windforma and its reference tower](images/windforma-cover.png)

Run OpenFOAM, inspect building pressures and transfer loads to structural nodes from a local Python workbench. Start by opening the solved 40 m tower and its surroundings. You can explore the packaged results without installing a CFD solver.

[User guide](user-guide.md) · [Download the offline tower](https://github.com/concrete-sangminlee/windforma/releases/download/v0.8.0/windforma-tower.html) · [Get the full workspace](https://github.com/concrete-sangminlee/windforma/releases/tag/v0.8.0) · [Browse the source](https://github.com/concrete-sangminlee/windforma)

| Engineering task | Guide |
| --- | --- |
| Import geometry, run a case and review pressures | [Workspace walkthrough](workspace.md) |
| Compare two synchronized wind probes | [Coherence and phase](wind-coherence.md) |
| Test a facade pressure surrogate on unseen geometries and winds | [Public benchmark](pressure-benchmark.md) |
| Map spatial ground roughness and compare downstream profiles | [Ground roughness experiment](ground-roughness.md) |
| Analyze a measured wind record | [Turbulence and moving averages](wind-record.md) |
| Share pressure evidence from a project | [Offline case report](user-guide.md#share-a-pressure-report) |
| Compare open-source engineering workflows | [Ten related projects](wind-engineering-projects.md) |
| Find governing winds and export simultaneous nodal loads | [Directional story loads](workspace.md#find-governing-winds-by-story) |
| Check base shear and overturning in OpenSees | [Structural import](structural-import.md) |
| Compare modal frequencies and transient drift in a cantilever | [Building response](building-response.md) |
| Compute KDS and ASCE design pressures | [Wind design worksheets](wind-design.md) |
| Compare CFD with experiments and review known discrepancies | [Validation](validation.md) · [TPU evidence](tpu-validation.md) |

![Sampled wind cases governing the reference tower story forces and moments](images/workspace-story-directions.jpg)

## Python CLI container

The versioned GitHub Container Registry image includes the Python CLI and solved examples. On a Linux amd64 host or a Docker installation with amd64 emulation, run the following command to see the available workflows.

```sh
docker run --rm ghcr.io/concrete-sangminlee/windforma:0.8.0 --help
```

Use the pinned OpenFOAM launcher in a checkout for fresh CFD solves. [Workspace instructions](workspace.md)

[Contribution guide](https://github.com/concrete-sangminlee/windforma/blob/main/CONTRIBUTING.md) · [Report a problem](https://github.com/concrete-sangminlee/windforma/issues/new/choose) · [Development roadmap](roadmap.md)
