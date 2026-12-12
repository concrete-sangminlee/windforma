"""Show which solvers the workspace can run and how to add the missing ones."""

from html import escape

from .workspace_shell import icon


def badge(ready: bool, ready_text: str = "Ready", missing_text: str = "Not found") -> str:
    return f'<span class="status {"passed" if ready else "review"}">{ready_text if ready else missing_text}</span>'


def facts(rows) -> str:
    return "<dl>" + "".join(f"<dt>{escape(label)}</dt><dd>{escape(str(value))}</dd>" for label, value in rows if value != "") + "</dl>"


def render_system(report: dict) -> str:
    foam, structural, machine, packages = report["openfoam"], report["opensees"], report["platform"], report["packages"]
    docker, native = foam["docker"], foam["native"]
    modes = {"docker": "Built-in Docker launcher", "native": "Native installation", "custom": "Custom launcher"}
    foam_rows = [("Run mode", modes[foam["mode"]]), ("Status", foam["summary"])]
    if foam["mode"] == "docker":
        foam_rows += [("Docker engine", docker["server_version"] or "not running"),
                      ("Solver image", "downloaded" if docker["image_present"] else "downloads on the first run (about 2.2 GB)"),
                      ("Release", docker["release"])]
    elif foam["mode"] == "native":
        foam_rows += [("OpenFOAM version", native["version"] or "unknown"),
                      ("Missing programs", ", ".join(native["missing_programs"]))]
    else:
        foam_rows += [("Launcher", foam["launcher"])]
    structural_rows = [("Status", structural["summary"]), ("OpenSeesPy", structural["version"]), ("NumPy", structural["numpy"])]
    machine_rows = [("Operating system", f'{machine["system"]} {machine["release"]}'), ("Architecture", machine["machine"]),
                    ("Processors", machine["processors"]), ("Python", machine["python"]), ("Windforma", packages["windforma"]),
                    ("Shapely", packages["shapely"] or "not installed"), ("SciPy", packages["scipy"] or "not installed"),
                    ("Desktop window", f'pywebview {packages["pywebview"]}' if packages["pywebview"] else "opens in the default browser")]
    guide = []
    if not foam["available"]:
        guide.append('''<li><strong>Install Docker to run OpenFOAM on Windows, macOS or Linux</strong>
          <p>Install Docker Desktop or Docker Engine and start it. Windforma then runs the pinned OpenFOAM v2512 image by itself;
          no shell script or separate OpenFOAM installation is required.</p>
          <pre tabindex="0"><code>windforma app --foam-launcher docker</code></pre></li>''')
    if not structural["available"]:
        guide.append('''<li><strong>Install the OpenSees engine</strong>
          <p>Frame analysis, stick response and load-import checks use OpenSeesPy and NumPy.</p>
          <pre tabindex="0"><code>python -m pip install "windforma[structural]"</code></pre></li>''')
    if not packages["pywebview"]:
        guide.append('''<li><strong>Optional: open Windforma in its own window</strong>
          <p>Without this package the same interface opens in your default browser.</p>
          <pre tabindex="0"><code>python -m pip install "windforma[desktop]"</code></pre></li>''')
    setup = (f'<section class="diagnostics" aria-labelledby="setup-heading"><h2 id="setup-heading">Finish setup</h2>'
             f'<div class="panel system-card"><ol class="steps">{"".join(guide)}</ol></div></section>') if guide else ""
    return f'''
    <div class="page-head"><div><p class="eyebrow">System</p><h1>Solvers and setup</h1>
      <p>Windforma drives OpenFOAM for the wind flow and OpenSees for the structure. This page shows what this computer can run now.</p></div>
      <div class="intro-actions"><a class="secondary" href="/system">Check again</a></div></div>
    <div class="system-grid">
      <section class="panel system-card" aria-labelledby="foam-heading">
        <header><h2 id="foam-heading">{icon("design")} OpenFOAM · wind flow</h2>{badge(foam["available"])}</header>
        {facts(foam_rows)}
      </section>
      <section class="panel system-card" aria-labelledby="opensees-heading">
        <header><h2 id="opensees-heading">{icon("frame")} OpenSees · structure</h2>{badge(structural["available"])}</header>
        {facts(structural_rows)}
      </section>
      <section class="panel system-card" aria-labelledby="machine-heading">
        <header><h2 id="machine-heading">{icon("system")} This computer</h2></header>
        {facts(machine_rows)}
      </section>
    </div>
    {setup}
    <section class="diagnostics" aria-labelledby="gpu-heading"><h2 id="gpu-heading">Graphics</h2>
      <div class="panel system-card"><p>The 3D views draw with WebGL 2, so the graphics processor renders pressure maps and frame animations.
        OpenFOAM and OpenSees themselves run on the processor.</p>
        <dl data-gpu-report><dt>Renderer</dt><dd data-gpu-renderer>Checking…</dd></dl></div></section>'''
