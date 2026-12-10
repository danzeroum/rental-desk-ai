// Página só para gerar imagens dos modelos do Assistente Certo (não faz parte do bpmnPlay).
import { createRoot } from 'react-dom/client';
import { useEffect } from 'react';
import { BpmnXmlConverter } from '@buildtovalue/core';
import { EditorConfigProvider, DiagramProvider, CanvasProvider, ViewerCanvas } from '@buildtovalue/react';
import '@buildtovalue/react/styles.css';

function wrap(text: string, max: number): string[] {
  const lines: string[] = [];
  let cur = '';
  for (const word of text.split(/\s+/)) {
    if (cur && (cur + ' ' + word).length > max) { lines.push(cur); cur = word; }
    else cur = cur ? cur + ' ' + word : word;
  }
  if (cur) lines.push(cur);
  return lines;
}

function Ready({ size }: { size: { w: number; h: number } }) {
  useEffect(() => {
    const t = setTimeout(() => {
      document.querySelector('svg.bpmnr-canvas')?.setAttribute('data-zoom-band', 'full');
      (window as any).__size = size;
    }, 300);
    return () => clearTimeout(t);
  }, [size]);
  return null;
}

async function main() {
  const f = new URLSearchParams(location.search).get('f')!;
  const xml = await (await fetch(`/processos/${f}`)).text();
  const original = new BpmnXmlConverter().fromXml(xml).diagram;
  const all: any[] = Object.values(original.nodes);
  const external = all.filter((n) => /Event$|Gateway$|^data/.test(n.type) && n.label);
  const notes = all.filter((n) => n.type === 'textAnnotation' && n.label);
  const nodes: Record<string, any> = {};
  for (const n of all) nodes[n.id] = external.includes(n) || notes.includes(n) ? { ...n, label: '' } : n;
  const diagram = { ...original, nodes };
  const pad = 30;
  const minX = Math.min(...all.map((n) => n.x)) - pad;
  const minY = Math.min(...all.map((n) => n.y)) - pad;
  const maxX = Math.max(...all.map((n) => n.x + n.width)) + pad;
  const maxY = Math.max(...all.map((n) => n.y + n.height)) + pad + 30;
  const w = maxX - minX, h = maxY - minY;
  const overlay = (
    <g>
      {external.map((n) => (
        <text key={n.id} x={n.x + n.width / 2} y={n.y + n.height + 14} textAnchor="middle" fontSize={11}
          fill="#3d3a35" paintOrder="stroke" stroke="#faf9f6" strokeWidth={3} strokeLinejoin="round">
          {wrap(n.label, 22).map((line, i) => (
            <tspan key={i} x={n.x + n.width / 2} dy={i === 0 ? 0 : 13}>{line}</tspan>
          ))}
        </text>
      ))}
      {notes.map((n) => (
        <text key={n.id} x={n.x + 8} y={n.y + 14} fontSize={11} fill="#3d3a35">
          {wrap(n.label, Math.floor(n.width / 6)).map((line, i) => (
            <tspan key={i} x={n.x + 8} dy={i === 0 ? 0 : 13}>{line}</tspan>
          ))}
        </text>
      ))}
    </g>
  );
  const root = document.getElementById('root')!;
  root.style.width = `${w}px`; root.style.height = `${h}px`;
  createRoot(root).render(
    <EditorConfigProvider>
      <DiagramProvider diagram={diagram as any}>
        <CanvasProvider initial={{ readOnly: true, viewport: { x: minX, y: minY, width: w, height: h } } as any}>
          <ViewerCanvas overlay={overlay} />
          <Ready size={{ w, h }} />
        </CanvasProvider>
      </DiagramProvider>
    </EditorConfigProvider>,
  );
}
main();
