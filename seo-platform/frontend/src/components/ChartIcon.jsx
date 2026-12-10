/** Small 28 x 22 pictograms for the chart menu. a = primary, b = secondary, c = muted. */
const A = 'var(--primary-2)';
const B = 'var(--warn)';
const C = '#43c58a';
const M = 'var(--line-2)';

const ICONS = {
  column: <><rect x="4" y="12" width="4" height="8" fill={A} /><rect x="10" y="7" width="4" height="13" fill={A} /><rect x="16" y="10" width="4" height="10" fill={A} /><rect x="22" y="4" width="4" height="16" fill={A} /></>,
  grouped: <><rect x="3" y="10" width="3" height="10" fill={A} /><rect x="7" y="6" width="3" height="14" fill={B} /><rect x="13" y="8" width="3" height="12" fill={A} /><rect x="17" y="4" width="3" height="16" fill={B} /><rect x="23" y="12" width="3" height="8" fill={A} /></>,
  bar: <><rect x="2" y="3" width="22" height="3" fill={A} /><rect x="2" y="8" width="16" height="3" fill={A} /><rect x="2" y="13" width="11" height="3" fill={A} /><rect x="2" y="18" width="6" height="3" fill={A} /></>,
  radar: <><polygon points="14,2 24,9 20,20 8,20 4,9" fill="none" stroke={M} /><polygon points="14,5 21,10 18,17 10,18 7,10" fill={A} fillOpacity=".4" stroke={A} /></>,
  bullet: <><rect x="2" y="5" width="24" height="12" fill={M} /><rect x="2" y="9" width="17" height="4" fill={A} /><rect x="21" y="6" width="1.5" height="10" fill={B} /></>,
  heatmap: <>{[0, 1, 2].flatMap((r) => [0, 1, 2, 3].map((c) => <rect key={`${r}${c}`} x={2 + c * 6.3} y={2 + r * 6.3} width="5.6" height="5.6" fill={A} fillOpacity={0.2 + ((r * 3 + c * 5) % 8) / 10} />))}</>,
  line: <polyline points="2,18 8,12 13,14 19,6 26,8" fill="none" stroke={A} strokeWidth="2" />,
  area: <><polygon points="2,20 2,14 8,9 14,12 20,5 26,8 26,20" fill={A} fillOpacity=".35" /><polyline points="2,14 8,9 14,12 20,5 26,8" fill="none" stroke={A} strokeWidth="1.5" /></>,
  combo: <><rect x="3" y="12" width="4" height="8" fill={A} /><rect x="10" y="9" width="4" height="11" fill={A} /><rect x="17" y="10" width="4" height="10" fill={A} /><polyline points="5,10 12,5 19,7 26,3" fill="none" stroke={B} strokeWidth="1.6" /></>,
  waterfall: <><rect x="2" y="6" width="4" height="14" fill={C} /><rect x="8" y="6" width="4" height="5" fill="#E5484D" /><rect x="14" y="11" width="4" height="4" fill="#E5484D" /><rect x="20" y="9" width="4" height="11" fill={A} /></>,
  candlestick: <><line x1="6" y1="3" x2="6" y2="19" stroke={C} /><rect x="4" y="7" width="4" height="8" fill={C} /><line x1="14" y1="5" x2="14" y2="20" stroke="#E5484D" /><rect x="12" y="8" width="4" height="9" fill="#E5484D" /><line x1="22" y1="2" x2="22" y2="16" stroke={C} /><rect x="20" y="4" width="4" height="8" fill={C} /></>,
  gantt: <><rect x="3" y="3" width="9" height="3.5" rx="1.5" fill={A} /><rect x="8" y="9" width="11" height="3.5" rx="1.5" fill={B} /><rect x="15" y="15" width="10" height="3.5" rx="1.5" fill={C} /></>,
  pie: <><circle cx="14" cy="11" r="9" fill={B} /><path d="M14 11 L14 2 A9 9 0 0 1 22.5 14 Z" fill={A} /><path d="M14 11 L22.5 14 A9 9 0 0 1 9 18.6 Z" fill={C} /></>,
  donut: <><circle cx="14" cy="11" r="7" fill="none" stroke={B} strokeWidth="4" /><path d="M14 4 A7 7 0 0 1 20.6 13.3" fill="none" stroke={A} strokeWidth="4" /></>,
  stacked: <><rect x="4" y="10" width="5" height="10" fill={A} /><rect x="4" y="6" width="5" height="4" fill={B} /><rect x="12" y="8" width="5" height="12" fill={A} /><rect x="12" y="3" width="5" height="5" fill={B} /><rect x="20" y="12" width="5" height="8" fill={A} /><rect x="20" y="8" width="5" height="4" fill={B} /></>,
  stackedbar: <><rect x="2" y="4" width="13" height="4" fill={A} /><rect x="15" y="4" width="8" height="4" fill={B} /><rect x="2" y="10" width="9" height="4" fill={A} /><rect x="11" y="10" width="7" height="4" fill={B} /><rect x="2" y="16" width="15" height="4" fill={A} /><rect x="17" y="16" width="5" height="4" fill={B} /></>,
  percent: <>{[4, 12, 20].map((x, i) => <g key={x}><rect x={x} y="2" width="5" height="18" fill={B} /><rect x={x} y={8 + i * 2} width="5" height={12 - i * 2} fill={A} /></g>)}</>,
  polar: <><path d="M14 11 L14 2 A9 9 0 0 1 21.8 6.5 Z" fill={A} /><path d="M14 11 L19 8 A6 6 0 0 1 18 16 Z" fill={B} /><path d="M14 11 L17 16 A6 6 0 0 1 8 13 Z" fill={C} /><path d="M14 11 L9 12 A5 5 0 0 1 12 6 Z" fill={A} fillOpacity=".5" /></>,
  treemap: <><rect x="2" y="2" width="13" height="18" fill={A} /><rect x="16" y="2" width="10" height="10" fill={B} /><rect x="16" y="13" width="5" height="7" fill={C} /><rect x="22" y="13" width="4" height="7" fill={A} fillOpacity=".5" /></>,
  sunburst: <><circle cx="14" cy="11" r="9.5" fill={A} fillOpacity=".35" /><path d="M14 11 L14 1.5 A9.5 9.5 0 0 1 23 14 Z" fill={B} fillOpacity=".6" /><circle cx="14" cy="11" r="5.5" fill={A} /><circle cx="14" cy="11" r="2.4" fill="var(--surface-2)" /></>,
  scatter: <>{[[5, 16], [8, 12], [11, 14], [14, 8], [17, 10], [20, 5], [23, 7]].map(([x, y]) => <circle key={x} cx={x} cy={y} r="1.5" fill={A} />)}</>,
  bubble: <><circle cx="8" cy="14" r="5" fill={A} fillOpacity=".7" /><circle cx="18" cy="8" r="6" fill={B} fillOpacity=".7" /><circle cx="22" cy="17" r="3" fill={C} fillOpacity=".8" /></>,
  boxplot: <>{[6, 14, 22].map((x, i) => <g key={x} stroke={A}><line x1={x} y1={3 + i * 2} x2={x} y2={19 - i} /><rect x={x - 3} y={7 + i} width="6" height="7" fill="var(--surface-2)" /><line x1={x - 3} y1={10 + i} x2={x + 3} y2={10 + i} /></g>)}</>,
  funnel: <><polygon points="2,2 26,2 22,7 6,7" fill={A} /><polygon points="7,8 21,8 18,13 10,13" fill={B} /><polygon points="10.5,14 17.5,14 16,19 12,19" fill={C} /></>,
  pyramid: <><polygon points="14,2 18,8 10,8" fill={A} /><polygon points="9.4,9 18.6,9 22,14 6,14" fill={B} /><polygon points="5.4,15 22.6,15 26,20 2,20" fill={C} /></>,
  sankey: <><rect x="2" y="3" width="2.5" height="8" fill={A} /><rect x="2" y="13" width="2.5" height="6" fill={B} /><rect x="23" y="4" width="2.5" height="14" fill={C} /><path d="M4.5 3 C14 3, 14 4, 23 4 L23 12 C14 12, 14 11, 4.5 11 Z" fill={A} fillOpacity=".4" /><path d="M4.5 13 C14 13, 14 12, 23 12 L23 18 C14 18, 14 19, 4.5 19 Z" fill={B} fillOpacity=".4" /></>,
  hierarchy: <><rect x="10" y="1" width="8" height="5" fill={A} /><line x1="14" y1="6" x2="14" y2="9" stroke={M} /><line x1="5" y1="9" x2="23" y2="9" stroke={M} /><line x1="5" y1="9" x2="5" y2="12" stroke={M} /><line x1="14" y1="9" x2="14" y2="12" stroke={M} /><line x1="23" y1="9" x2="23" y2="12" stroke={M} /><rect x="2" y="12" width="6" height="5" fill={B} /><rect x="11" y="12" width="6" height="5" fill={B} /><rect x="20" y="12" width="6" height="5" fill={B} /></>,
  map: <>{[[4, 6], [6, 6], [8, 6], [5, 8], [7, 8], [6, 10], [7, 13], [8, 15], [14, 5], [16, 5], [18, 5], [20, 5], [22, 5], [14, 8], [16, 8], [18, 8], [20, 8], [15, 11], [16, 14], [23, 15], [24, 16]].map(([x, y], i) => <circle key={i} cx={x} cy={y} r="0.9" fill={i % 5 === 0 ? B : A} />)}</>,
  gauge: <><path d="M4 17 A10 10 0 0 1 24 17" fill="none" stroke={M} strokeWidth="4" /><path d="M4 17 A10 10 0 0 1 19 8.4" fill="none" stroke={A} strokeWidth="4" /></>,
  ring: <><circle cx="14" cy="11" r="7.5" fill="none" stroke={M} strokeWidth="3" /><path d="M14 3.5 A7.5 7.5 0 1 1 6.6 12.3" fill="none" stroke={A} strokeWidth="3" /></>,
  progress: <><rect x="2" y="4" width="24" height="3" rx="1.5" fill={M} /><rect x="2" y="4" width="17" height="3" rx="1.5" fill={A} /><rect x="2" y="10" width="24" height="3" rx="1.5" fill={M} /><rect x="2" y="10" width="10" height="3" rx="1.5" fill={B} /><rect x="2" y="16" width="24" height="3" rx="1.5" fill={M} /><rect x="2" y="16" width="21" height="3" rx="1.5" fill={C} /></>,
  thermometer: <><rect x="12" y="2" width="4" height="14" rx="2" fill={M} /><rect x="13" y="7" width="2" height="10" fill="#E5484D" /><circle cx="14" cy="17.5" r="3.5" fill="#E5484D" /></>,
};

export default function ChartIcon({ id }) {
  return (
    <svg className="chart-glyph" viewBox="0 0 28 22" width="30" height="24" aria-hidden="true">{ICONS[id] || ICONS.column}</svg>
  );
}
