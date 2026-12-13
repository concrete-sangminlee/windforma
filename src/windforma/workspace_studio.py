"""Lay out the interactive 3D surface view for a case."""

from html import escape

from .workspace_shell import icon
from .workspace_static import static_url


def render_studio(url: str, name: str, downloads: str = "") -> str:
    return f'''
    <section class="studio" id="case-geometry" tabindex="-1" aria-labelledby="studio-heading"
      data-studio="{escape(url)}" data-studio-name="{escape(name)}" data-studio-download="{escape(downloads)}">
      <div class="studio-stage">
        <h2 id="studio-heading" class="visually-hidden">3D surface view</h2>
        <div class="viewport-host" data-viewport></div>
        <div class="studio-toolbar">
          <div class="tool-group" role="group" aria-label="Camera view">
            <button type="button" class="tool-button" data-view="iso" aria-pressed="true">3D</button>
            <button type="button" class="tool-button" data-view="top" aria-pressed="false">Plan</button>
            <button type="button" class="tool-button" data-view="south" aria-pressed="false">South</button>
            <button type="button" class="tool-button" data-view="east" aria-pressed="false">East</button>
            <button type="button" class="tool-button" data-action="fit" aria-label="Fit the model to the view"
              title="Fit to view (F)">{icon("fit", 16)}</button>
          </div>
          <div class="tool-group" role="group" aria-label="Export">
            <button type="button" class="tool-button" data-action="snapshot" aria-label="Save this view as a PNG image"
              title="Save image">{icon("camera", 16)}<span>Image</span></button>
          </div>
        </div>
        <div class="studio-legend" data-legend role="group" aria-label="Colour scale" hidden>
          <strong data-legend-title>Pressure coefficient Cp</strong>
          <canvas class="legend-bar" width="256" height="8" data-legend-bar aria-hidden="true"></canvas>
          <div class="legend-ticks"><span data-legend-min></span><span data-legend-mid>0</span><span data-legend-max></span></div>
        </div>
        <div class="studio-live" data-live hidden><p><i aria-hidden="true"></i><strong data-live-title>Live preview</strong>
          <span data-live-count></span></p><p data-live-note>Unconverged pressure, not a result.</p></div>
        <p class="studio-status" data-studio-status role="status">Loading surface…</p>
        <div class="studio-probe" data-probe hidden></div>
        <noscript><p class="viewport-fallback">The 3D view requires JavaScript. Tables and exports remain available.</p></noscript>
      </div>
      <aside class="studio-inspector" aria-label="3D view settings">
        <div class="inspector-section"><h3>Result</h3>
          <div class="field-row"><label for="studio-field">Colour by</label>
            <select id="studio-field" data-field><option value="cp">Cp</option>
              <option value="pressure_pa">Pressure (Pa)</option><option value="none">Geometry only</option></select></div>
          <div class="field-row"><label for="studio-range">Scale</label>
            <select id="studio-range" data-range-mode><option value="auto">Automatic</option>
              <option value="custom">Custom limit</option></select></div>
          <div class="field-row" data-custom-range hidden><label for="studio-limit">± Limit</label>
            <input id="studio-limit" type="number" min="0" step="any" inputmode="decimal" data-range-limit></div>
          <div class="field-row"><label for="studio-bands">Bands</label>
            <select id="studio-bands" data-bands><option value="0">Smooth</option><option value="8">8</option>
              <option value="12" selected>12</option><option value="16">16</option></select></div>
        </div>
        <div class="inspector-section"><h3>Layers</h3>
          <label class="check-row"><input type="checkbox" data-layer="context" checked><i class="swatch-context"></i>Surroundings</label>
          <label class="check-row"><input type="checkbox" data-layer="edges" checked><i class="swatch-edges"></i>Mesh edges</label>
          <label class="check-row"><input type="checkbox" data-layer="wind" checked><i class="swatch-wind"></i>Wind direction</label>
          <label class="check-row"><input type="checkbox" data-layer="domain"><i class="swatch-domain"></i>Flow domain</label>
          <label class="check-row"><input type="checkbox" data-layer="grid" checked>Ground grid</label>
        </div>
        <div class="inspector-section"><h3>Extremes</h3>
          <div class="field-row" data-surface-row hidden><label for="studio-surface">Pressure surface</label>
            <select id="studio-surface" data-surface><option value="target">Target building</option>
              <option value="context">Surroundings</option></select></div>
          <ul class="extreme-list" data-extremes></ul></div>
        <div class="inspector-section"><h3>Selected face</h3><div data-selection></div></div>
        <div class="inspector-section"><h3>Reference wind</h3><div data-reference><p>Not recorded for this case.</p></div></div>
      </aside>
    </section>
    <script src="{static_url("viewport.js")}" defer></script><script src="{static_url("studio.js")}" defer></script>'''
