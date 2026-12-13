---
title: Install and run
---

# Install and run on Windows, macOS and Linux

Windforma is one Python package with one interface. The same workspace opens in a desktop window or in any modern browser, so a project behaves the same on every platform.

![The Windforma application with its sidebar, case list and starting points](images/workspace-app-home.jpg)

## Install

Use Python 3.11 or later in a virtual environment. Windforma is published on its [GitHub releases page](https://github.com/concrete-sangminlee/windforma/releases), not on PyPI, so give pip the address of the release wheel.

```sh
python -m pip install "windforma[structural,geometry,desktop] @ https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-0.13.0-py3-none-any.whl"
```

To install without a network connection, download the wheel from the release files and install it by path.

```sh
python -m pip install "./windforma-0.13.0-py3-none-any.whl[structural,geometry,desktop]"
```

| Extra | Adds | Needed for |
| --- | --- | --- |
| `structural` | NumPy and OpenSeesPy 3.8.0 | Frame analysis, time histories and structural verification |
| `geometry` | Shapely | Imported STL buildings and surroundings |
| `desktop` | pywebview | A native application window |
| `tpu` | SciPy | The TPU wind-tunnel comparison |

## Start

```sh
windforma app
```

`windforma app` opens the workspace in its own window when the desktop extra is installed, and otherwise in your default browser. `windforma workspace --root runs` serves the same pages for a browser and prints the local address. Both listen only on this computer.

Open **Solvers and setup** in the sidebar to see which engines were found, their versions and what to install next.

## OpenFOAM

Solved examples, design worksheets, the frame analysis and time histories work without OpenFOAM. Running a new CFD case needs OpenFOAM v2512.

| Platform | Recommended route |
| --- | --- |
| Linux | A native OpenFOAM v2512 install, or Docker |
| macOS and Windows | Docker Desktop. Windforma starts the pinned OpenFOAM image itself |

By default Windforma uses a native install when it finds one and Docker otherwise. Choose explicitly with `--foam-launcher native` or `--foam-launcher docker`. The Docker route runs the pinned image without network access, as the calling user, with only the case folder mounted.

## Graphics and performance

![The pressure studio colours the solved tower and its neighbour by pressure coefficient](images/workspace-pressure-studio.jpg)

The 3D pressure studio and frame views draw with WebGL 2 on your graphics card, in the desktop window and in the browser alike. Without WebGL 2 the pages fall back to tables and charts.

OpenFOAM and OpenSees run on the processor. Windforma does not add GPU acceleration to either solver; CFD run time is set by OpenFOAM, the mesh and the number of ranks you choose.

## What is tested

Continuous integration runs the unit tests on Python 3.11 to 3.14 and the full browser workflow, with real OpenFOAM and OpenSees solves, on Linux. The desktop window and native Windows and macOS installs are not yet part of automated testing. Please [report](https://github.com/concrete-sangminlee/windforma/issues) what you find on those platforms.
