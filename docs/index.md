---
title: Windforma
---

# Building wind engineering with Windforma

![Windforma and its reference tower](images/windforma-cover.png)

Start with a solved 40 m tower. You can inspect the pressure on a roof face, follow the forces into four structural nodes and compare the resulting motion with an analytical cantilever.

**[Take the visual tour](gallery.md)** · **[Download the offline pressure viewer](https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-tower.html)** · **[Install the workspace](user-guide.md#start-the-local-workspace)**

## Run and inspect a building

| Task | Guide |
| --- | --- |
| Set up a building, run OpenFOAM and inspect a solved case | [First project](user-guide.md#run-a-building) · [Workspace walkthrough](workspace.md) |
| Find a facade pressure and send the result to a colleague | [Inspect a face](user-guide.md#your-first-result) · [Share an offline report](user-guide.md#share-a-pressure-report) |
| Analyze a wind record or compare synchronized probes | [Turbulence and gusts](wind-record.md) · [Coherence and phase](wind-coherence.md) |
| Map spatial ground roughness and compare velocity profiles | [Ground roughness experiment](ground-roughness.md) |

## Check a design or structural result

| Task | Guide |
| --- | --- |
| Install on Windows, macOS or Linux and open the application | [Install and run](install.md) |
| Apply CFD story loads to a 3D OpenSees moment frame | [Frame analysis](frame-analysis.md) |
| Shake a frame with an earthquake record or gusting wind | [Time history analysis](time-history.md) |
| Calculate supported KDS and ASCE design pressures | [Wind load worksheets and assumptions](wind-design.md) |
| Find a governing wind direction and export one complete load case | [Directional story loads](workspace.md#find-governing-winds-by-story) |
| Find the governing drift interval and check a project criterion | [Drift utilization, signed peaks and CLI acceptance](building-response.md#check-a-project-drift-limit) |
| Share a structural model comparison with a reviewer | [Offline report and reproducible source records](building-response.md#share-an-offline-comparison) |
| Check node forces, support shear and overturning in OpenSees | [Pressure load transfer](structural-import.md) |
| Compare natural frequencies, displacement histories and signed drift | [Saved reference](building-response.md) · [Calculate a project response](building-response.md#verify-your-projects-response-in-the-workspace) · [Compare structural models](building-response.md#compare-two-structural-models) |

## Evaluate the evidence

| Task | Guide |
| --- | --- |
| Compare CFD with wind-tunnel data and inspect known discrepancies | [Validation cases](validation.md) · [TPU pressure evidence](tpu-validation.md) |
| Evaluate a pressure predictor on unseen shapes and directions | [Public benchmark and evaluator](pressure-benchmark.md) |
| Review execution cost or compare engineering methods | [Performance measurements](performance.md) · [Ten related projects](wind-engineering-projects.md) |

## Python CLI container

The release includes a Linux amd64 CLI image, wheel, source distribution, pressure benchmark, structural response data and offline viewer. On a Linux amd64 host or with amd64 emulation, list the CLI workflows with the following command. [Release files](https://github.com/concrete-sangminlee/windforma/releases/tag/v0.13.0)

```sh
docker run --rm ghcr.io/concrete-sangminlee/windforma:0.13.0 --help
```

[Get help](https://github.com/concrete-sangminlee/windforma/blob/main/SUPPORT.md) · [Contribute](https://github.com/concrete-sangminlee/windforma/blob/main/CONTRIBUTING.md) · [Roadmap](roadmap.md) · [Source repository](https://github.com/concrete-sangminlee/windforma)
