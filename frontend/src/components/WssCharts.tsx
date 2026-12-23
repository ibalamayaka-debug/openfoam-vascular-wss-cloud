import React from 'react';
import type { VascularWssMetrics } from '../types';

interface Props {
  metrics: VascularWssMetrics;
  axTitle: string;
  axSub: string;
  beatTitle: string;
  beatSub: string;
}

function makePath(xs: number[], ys: number[], w: number, h: number, pad: number, xMin: number, xMax: number, yMin: number, yMax: number) {
  if (!xs.length) return '';
  const sx = (x: number) => pad + ((x - xMin) / Math.max(xMax - xMin, 1e-6)) * (w - 2 * pad);
  const sy = (y: number) => h - pad - ((y - yMin) / Math.max(yMax - yMin, 1e-6)) * (h - 2 * pad);
  return xs.map((x, i) => `${i === 0 ? 'M' : 'L'}${sx(x).toFixed(1)},${sy(ys[i]).toFixed(1)}`).join(' ');
}

export const WssCharts: React.FC<Props> = ({ metrics, axTitle, axSub, beatTitle, beatSub }) => {
  const ax = metrics.charts.axial_biomarkers;
  const bt = metrics.charts.cardiac_cycle;
  const W = 520;
  const H = 175;
  const P = 28;

  const sMin = Math.min(...ax.s_over_d, 0);
  const sMax = Math.max(...ax.s_over_d, 8);
  const twMax = Math.max(...ax.tawss_pa, 2.0);
  const osiMax = Math.max(...ax.osi, 0.35);

  const tMin = Math.min(...bt.t_phase, 0);
  const tMax = Math.max(...bt.t_phase, 1);
  const uMax = Math.max(...bt.u_max_ms, 0.5);
  const wssMax = Math.max(...bt.wss_max_pa, 2.0);

  return (
    <div className="charts-grid">
      <div className="chart-card">
        <div className="chart-head">
          <h3>{axTitle}</h3>
          <p>{axSub}</p>
        </div>
        <svg viewBox={`0 0 ${W} ${H}`} className="chart-svg">
          <line x1={P} y1={H - P} x2={W - P} y2={H - P} stroke="#334155" />
          <line x1={P} y1={P} x2={P} y2={H - P} stroke="#334155" />
          <path d={makePath(ax.s_over_d, ax.tawss_pa, W, H, P, sMin, sMax, 0, twMax)} fill="none" stroke="#f97316" strokeWidth={2.3} />
          <path d={makePath(ax.s_over_d, ax.osi, W, H, P, sMin, sMax, 0, osiMax)} fill="none" stroke="#38bdf8" strokeWidth={2.2} strokeDasharray="5 3" />
          <text x={P + 6} y={P + 10} fill="#f97316" fontSize="10">TAWSS (max {twMax.toFixed(2)} Pa)</text>
          <text x={W - 155} y={P + 10} fill="#38bdf8" fontSize="10">OSI (max {Math.max(...ax.osi, 0).toFixed(3)})</text>
          <text x={W / 2 - 20} y={H - 6} fill="#94a3b8" fontSize="10">Axial s / D</text>
        </svg>
      </div>

      <div className="chart-card">
        <div className="chart-head">
          <h3>{beatTitle}</h3>
          <p>{beatSub}</p>
        </div>
        <svg viewBox={`0 0 ${W} ${H}`} className="chart-svg">
          <line x1={P} y1={H - P} x2={W - P} y2={H - P} stroke="#334155" />
          <line x1={P} y1={P} x2={P} y2={H - P} stroke="#334155" />
          <path d={makePath(bt.t_phase, bt.u_max_ms, W, H, P, tMin, tMax, 0, uMax)} fill="none" stroke="#ec4899" strokeWidth={2.3} />
          <path d={makePath(bt.t_phase, bt.wss_max_pa, W, H, P, tMin, tMax, 0, wssMax)} fill="none" stroke="#22c55e" strokeWidth={2.1} strokeDasharray="5 3" />
          <text x={P + 6} y={P + 10} fill="#ec4899" fontSize="10">U_max (peak {uMax.toFixed(2)} m/s)</text>
          <text x={W - 175} y={P + 10} fill="#22c55e" fontSize="10">Peak WSS ({wssMax.toFixed(1)} Pa)</text>
          <text x={W / 2 - 36} y={H - 6} fill="#94a3b8" fontSize="10">Cardiac Phase t / T</text>
        </svg>
      </div>
    </div>
  );
};
