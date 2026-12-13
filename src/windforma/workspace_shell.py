"""Lay out every workspace page inside one application shell."""

from html import escape
from importlib.metadata import PackageNotFoundError, version

from .workspace_static import static_url


SCOPE_NOTE = "Numerical checks describe solver behavior. Engineering design requires physical validation."

ICONS = {
    "cases": '<path d="M3 7.5A1.5 1.5 0 0 1 4.5 6h4.6l2 2.4h8.4A1.5 1.5 0 0 1 21 9.9v8.6a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z"/>',
    "studies": '<circle cx="12" cy="12" r="9"/><path d="m15.5 8.5-2 5-5 2 2-5z"/>',
    "example": '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9z"/><path d="m4 7.5 8 4.5 8-4.5M12 12v9"/>',
    "new": '<rect x="4" y="4" width="16" height="16" rx="2.5"/><path d="M12 8.5v7M8.5 12h7"/>',
    "stl": '<path d="M12 15V4m0 0-4 4m4-4 4 4"/><path d="M4 14v4.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V14"/>',
    "geometry": '<path d="M4 8V5.5A1.5 1.5 0 0 1 5.5 4H8M16 4h2.5A1.5 1.5 0 0 1 20 5.5V8M20 16v2.5a1.5 1.5 0 0 1-1.5 1.5H16M8 20H5.5A1.5 1.5 0 0 1 4 18.5V16"/><path d="m8.5 12.2 2.4 2.4 4.6-5"/>',
    "frame": '<path d="M6 21V4h12v17M6 9.5h12M6 15h12M12 4v17M3.5 21h17"/>',
    "history": '<path d="M8 20V8.5h8V20M8 14.2h8M2.5 20h19"/><path d="m3 5.5 2.2-2 2.3 2 2.2-2 2.3 2 2.2-2 2.3 2 2.2-2 2.3 2"/>',
    "response": '<path d="M3 12h3.5l2.5-7 4 14 3-9 1.5 2H21"/>',
    "import": '<path d="M4 7h11m0 0-3-3m3 3-3 3M20 17H9m0 0 3-3m-3 3 3 3"/>',
    "design": '<path d="M3 9h10.5a2.5 2.5 0 1 0-2.5-2.5M3 13h15a2.5 2.5 0 1 1-2.5 2.5M3 17h7.5a2 2 0 1 1-2 2"/>',
    "record": '<path d="M4 4v16h16"/><path d="m7.5 15 3.5-4.5 3 2.5 4.5-6"/>',
    "coherence": '<path d="M3 9c2.2 0 2.2-3 4.5-3S9.8 9 12 9s2.2-3 4.5-3S18.8 9 21 9M3 17c2.2 0 2.2-3 4.5-3s2.3 3 4.5 3 2.2-3 4.5-3 2.3 3 4.5 3"/>',
    "validation": '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r=".8"/>',
    "benchmark": '<path d="M4 20V10M10 20V4M16 20v-7M21 20H3"/>',
    "system": '<rect x="6.5" y="6.5" width="11" height="11" rx="1.5"/><path d="M10 3v3.5M14 3v3.5M10 17.5V21M14 17.5V21M3 10h3.5M3 14h3.5M17.5 10H21M17.5 14H21"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/>',
    "close": '<path d="m6 6 12 12M18 6 6 18"/>',
    "download": '<path d="M12 4v11m0 0-4-4m4 4 4-4M4 19.5h16"/>',
    "play": '<path d="M7 4.5v15l12-7.5z"/>',
    "pause": '<path d="M8 5v14M16 5v14"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "alert": '<path d="M12 4 2.5 20h19z"/><path d="M12 10v4.5M12 17.3v.2"/>',
    "camera": '<path d="M4 8.5A1.5 1.5 0 0 1 5.5 7h2.3l1.4-2h5.6l1.4 2h2.3A1.5 1.5 0 0 1 20 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5z"/><circle cx="12" cy="13" r="3.5"/>',
    "fit": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
    "layers": '<path d="m12 4 9 5-9 5-9-5z"/><path d="m3 14 9 5 9-5"/>',
    "arrow": '<path d="M5 12h14m0 0-5-5m5 5-5 5"/>',
    "print": '<path d="M7 8V4h10v4M7 17H5.5A1.5 1.5 0 0 1 4 15.5v-6A1.5 1.5 0 0 1 5.5 8h13A1.5 1.5 0 0 1 20 9.5v6a1.5 1.5 0 0 1-1.5 1.5H17"/><path d="M7 13.5h10V20H7z"/>',
}

NAVIGATION = (
    ("Workspace", (
        ("cases", "/", "Cases", "cases"),
        ("studies", "/studies", "Direction studies", "studies"),
        ("example", "/example", "Solved example", "example"),
    )),
    ("Create", (
        ("new", "/new", "Rectangular case", "new"),
        ("new-stl", "/new-stl", "Import STL", "stl"),
        ("geometry", "/geometry", "Check STL", "geometry"),
    )),
    ("Structure", (
        ("frame", "/example/frame-analysis", "Frame analysis", "frame"),
        ("history", "/time-history", "Time history", "history"),
        ("response", "/example/building-response", "Stick response", "response"),
        ("import", "/example/structural-import", "Load import check", "import"),
    )),
    ("Design wind", (
        ("design", "/wind-design", "Wind design", "design"),
        ("record", "/wind-record", "Wind record", "record"),
        ("coherence", "/wind-coherence", "Paired probes", "coherence"),
    )),
    ("Validation", (
        ("validation", "/validation", "Pressure validation", "validation"),
        ("benchmark", "/pressure-benchmark", "Pressure benchmark", "benchmark"),
    )),
    ("System", (
        ("system", "/system", "Solvers and setup", "system"),
    )),
)

SECTIONS = (
    ("/example/time-history", "history"), ("/time-history", "history"),
    ("/example/response-spectrum", "history"), ("/response-spectrum", "history"),
    ("/example/gust-history", "history"), ("/gust-history", "history"),
    ("/example/frame-analysis", "frame"), ("/frame-analysis", "frame"),
    ("/example/building-response", "response"), ("/building-response", "response"),
    ("/compare-building-responses", "response"),
    ("/example/structural-import", "import"), ("/structural-import", "import"),
    ("/example", "example"), ("/new-tower", "example"),
    ("/new-stl", "new-stl"), ("/new-study", "studies"), ("/new", "new"),
    ("/geometry", "geometry"),
    ("/studies", "studies"), ("/study", "studies"), ("/run-study", "studies"), ("/story-directions", "studies"),
    ("/wind-design", "design"), ("/wind-record", "record"), ("/wind-coherence", "coherence"),
    ("/validation", "validation"), ("/tap-validation", "validation"),
    ("/pressure-benchmark", "benchmark"),
    ("/system", "system"),
)


def icon(name: str, size: int = 18) -> str:
    return (f'<svg class="icon" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
            f'{ICONS[name]}</svg>')


def section_key(path: str) -> str:
    for prefix, key in SECTIONS:
        if path == prefix or path.startswith(prefix + "/") or (prefix != "/new" and path.startswith(prefix + "-")):
            return key
    return "cases"


def mark_current(page: str, path: str) -> str:
    key = section_key(path)
    return page.replace(f'data-nav="{key}"', f'data-nav="{key}" aria-current="page"', 1)


def release() -> str:
    try:
        return version("windforma")
    except PackageNotFoundError:
        return ""


def report_actions(badge: str) -> str:
    return (f'<div class="page-actions">{badge}<button type="button" class="secondary" data-print>'
            f'{icon("print", 16)}Print report</button></div>')


def report_sheet(analysis: str, engines: tuple[str, ...], record: str, digest: str) -> str:
    build = release()
    software = " · ".join((f"Windforma {build}" if build else "Windforma", *engines))
    return f'''<section class="report-sheet" aria-label="Calculation report">
      <dl class="fact-grid report-facts">
        <div><dt>Analysis</dt><dd>{escape(analysis)}</dd></div>
        <div><dt>Software</dt><dd>{escape(software)}</dd></div>
        <div><dt>Printed</dt><dd data-printed></dd></div>
        <div class="report-record"><dt>Analysis record</dt><dd>{escape(record)} · SHA-256 <code>{escape(digest)}</code></dd></div>
      </dl>
      <dl class="fact-grid report-sign"><div><dt>Prepared by</dt><dd></dd></div><div><dt>Checked by</dt><dd></dd></div>
        <div><dt>Date</dt><dd></dd></div></dl>
      <p>Every result in this report comes from the analysis record named above. The SHA-256 fingerprint identifies that
      file, and the record lists the fingerprints of its input files.</p>
    </section>'''


def navigation() -> str:
    groups = []
    for heading, items in NAVIGATION:
        links = "".join(
            f'<li><a href="{url}" data-nav="{key}">{icon(symbol)}<span>{label}</span></a></li>'
            for key, url, label, symbol in items
        )
        groups.append(f'<div class="nav-group"><p class="nav-heading">{heading}</p><ul>{links}</ul></div>')
    return "".join(groups)


def commands() -> str:
    entries = [(label, url, heading) for heading, items in NAVIGATION for _, url, label, _ in items]
    entries += [("Run the tower example", "/new-tower", "Create"),
                ("Explore a synthetic wind record", "/wind-record?example=1", "Design wind")]
    return "".join(f'<li role="none"><a role="option" aria-selected="false" tabindex="-1" href="{escape(url)}">'
                   f'<strong>{escape(label)}</strong><span>{escape(heading)}</span></a></li>' for label, url, heading in entries)


def render_page(title: str, content: str, *, extra_css: str | None = None, scripts: tuple[str, ...] = ()) -> str:
    extra_style = f'<link rel="stylesheet" href="{static_url(extra_css)}">' if extra_css else ""
    extra_scripts = "".join(f'<script src="{static_url(name)}" defer></script>' for name in scripts)
    build = release()
    build_note = f'<p class="app-version">Windforma {escape(build)}</p>' if build else ""
    return f'''<!doctype html>
<html lang="en" data-theme="light">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <title>{escape(title)} · Windforma</title>
  <script src="{static_url("theme.js")}"></script>
  <link rel="stylesheet" href="{static_url("app.css")}">{extra_style}
  <script src="{static_url("app.js")}" defer></script>{extra_scripts}
</head>
<body>
  <a class="skip-link" href="#workspace-main">Skip to content</a>
  <div class="app-shell">
    <aside class="app-sidebar" id="app-sidebar">
      <a class="brand" href="/" aria-label="Windforma home">
        <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
          <rect width="32" height="32" rx="8" class="brand-tile"/>
          <path class="brand-mark" d="M7 11h11.5a3 3 0 1 0-3-3M7 16h16a3 3 0 1 1-3 3M7 21h8.5a2.5 2.5 0 1 1-2.5 2.5"
            fill="none" stroke-width="2.2" stroke-linecap="round"/>
        </svg>
        <span>Windforma</span>
      </a>
      <nav class="app-nav" aria-label="Primary">{navigation()}</nav>
      {build_note}
    </aside>
    <div class="app-scrim" data-sidebar-close hidden></div>
    <div class="app-body">
      <header class="app-topbar">
        <button type="button" class="icon-button sidebar-toggle" data-sidebar-toggle aria-controls="app-sidebar"
          aria-expanded="false" aria-label="Open navigation">{icon("menu", 20)}</button>
        <p class="app-title">{escape(title)}</p>
        <button type="button" class="command-trigger" data-command-open aria-haspopup="dialog">
          {icon("search", 16)}<span>Search cases and tools</span><kbd>Ctrl K</kbd></button>
        <a class="activity-pill" href="/" data-activity="/activity.json" hidden>
          <svg viewBox="0 0 20 20" aria-hidden="true"><circle class="run-ring-track" cx="10" cy="10" r="7.5"/>
            <g class="run-ring-arc"><circle class="run-ring-value" cx="10" cy="10" r="7.5" pathLength="100"/></g>
            <path class="run-ring-check" d="M6.4 10.3l2.4 2.4 4.8-5" pathLength="100"/></svg>
          <span data-activity-name></span> <small data-activity-detail></small></a>
        <div class="engine-status" data-engine-status="/system.json">
          <a class="engine-pill" href="/system" data-engine="openfoam"><i aria-hidden="true"></i>OpenFOAM
            <span class="visually-hidden" data-engine-state>status loading</span></a>
          <a class="engine-pill" href="/system" data-engine="opensees"><i aria-hidden="true"></i>OpenSees
            <span class="visually-hidden" data-engine-state>status loading</span></a>
        </div>
        <button type="button" class="icon-button" data-theme-toggle aria-label="Switch colour theme">
          <span class="theme-light">{icon("moon", 18)}</span><span class="theme-dark">{icon("sun", 18)}</span></button>
      </header>
      <main class="frame" id="workspace-main" tabindex="-1">
        {content}
        <p class="scope">{SCOPE_NOTE}</p>
      </main>
    </div>
  </div>
  <dialog class="command-palette" data-command-palette aria-label="Search cases and tools">
    <div class="command-search">{icon("search", 18)}
      <input type="search" data-command-input placeholder="Search cases and tools" autocomplete="off" spellcheck="false"
        role="combobox" aria-expanded="true" aria-controls="command-results" aria-autocomplete="list"
        aria-label="Search cases and tools">
      <kbd>Esc</kbd></div>
    <ul class="command-results" id="command-results" role="listbox" data-command-results>{commands()}</ul>
    <p class="command-empty" data-command-empty hidden>No matching case or tool.</p>
  </dialog>
</body>
</html>'''


def render_error(status: int, reason: str, detail: str) -> str:
    return render_page(f"{status} {reason}", f'''
    <section class="error-page" aria-labelledby="error-heading">
      <p class="error-code">{status}</p>
      <h1 id="error-heading">{escape(reason)}</h1>
      <p>{escape(detail)}</p>
      <div class="intro-actions"><a class="primary" href="/">Open cases</a>
        <a class="secondary" href="/system">Check solvers</a></div>
    </section>''')
