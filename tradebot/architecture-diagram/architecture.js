(() => {
  'use strict';

  const theme = document.querySelector('#theme');
  const status = document.querySelector('#diagram-status');
  const panels = [...document.querySelectorAll('.diagram-panel')];
  const definitions = panels.map(panel => panel.querySelector('.diagram-source').textContent);
  const scales = new Map(panels.map(panel => [panel.id, 1]));
  let rendering = false;
  let pending = false;
  let revision = 0;

  function selectPanel() {
    const selected = document.querySelector('input[name="diagram"]:checked').value;
    panels.forEach(panel => { panel.hidden = panel.id !== selected; });
  }

  function zoom(panel, action) {
    const current = scales.get(panel.id);
    const scale = action === 'reset' ? 1 : Math.max(0.5, Math.min(3, current + (action === 'in' ? 0.25 : -0.25)));
    scales.set(panel.id, scale);
    const svg = panel.querySelector('svg');
    if (svg) {
      const width = Number(svg.dataset.baseWidth);
      svg.style.width = `${width * scale}px`;
    }
    panel.querySelector('output').textContent = `${Math.round(scale * 100)}%`;
  }

  async function render() {
    if (!window.mermaid) {
      status.textContent = 'Interactive diagrams unavailable: the CDN could not load. Use the static overview and source definitions below.';
      return;
    }
    if (rendering) {
      pending = true;
      return;
    }
    rendering = true;
    status.textContent = 'Rendering diagrams…';
    panels.forEach(panel => panel.querySelectorAll('button').forEach(button => { button.disabled = true; }));
    let failed = 0;
    try {
      window.mermaid.initialize({
        startOnLoad: false,
        securityLevel: 'strict',
        theme: theme.checked ? 'dark' : 'default',
        flowchart: { htmlLabels: false, useMaxWidth: false },
        sequence: { useMaxWidth: false },
        fontFamily: 'system-ui, sans-serif'
      });
      for (const [index, panel] of panels.entries()) {
        const canvas = panel.querySelector('.diagram-canvas');
        try {
          const { svg } = await window.mermaid.render(`tradebot-${revision++}-${index}`, definitions[index]);
          canvas.innerHTML = svg;
          const graphic = canvas.querySelector('svg');
          graphic.setAttribute('role', 'img');
          graphic.setAttribute('aria-label', panel.querySelector('h3').textContent);
          const width = graphic.viewBox.baseVal.width || 1000;
          graphic.dataset.baseWidth = String(width);
          zoom(panel, 'reset');
          panel.querySelectorAll('button').forEach(button => { button.disabled = false; });
        } catch {
          failed += 1;
          canvas.textContent = 'This diagram could not render. Expand its source definition below or use the static overview.';
        }
      }
      status.textContent = failed ? `${failed} diagram(s) could not render; source definitions remain available.` : 'All three diagrams ready. Select a view; use zoom controls and scroll to explore.';
    } catch {
      status.textContent = 'Interactive initialization failed. The static overview and source definitions remain available.';
    } finally {
      rendering = false;
      selectPanel();
      if (pending) {
        pending = false;
        void render();
      }
    }
  }

  document.querySelectorAll('input[name="diagram"]').forEach(input => input.addEventListener('change', selectPanel));
  panels.forEach(panel => panel.querySelectorAll('[data-zoom]').forEach(button => {
    button.addEventListener('click', () => zoom(panel, button.dataset.zoom));
  }));
  theme.addEventListener('change', () => { void render(); });
  void render();
})();
