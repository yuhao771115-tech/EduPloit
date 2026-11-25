import type { CSSProperties } from "react";
import type { ChartVisual } from "./presentationTypes";

const format = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 6 });

export function PresentationChart({ chart, color, font, width, height, position }: {
  chart: ChartVisual; color: string; font?: string; width: number; height: number; position: CSSProperties;
}) {
  const { labels, values, unit } = chart.data;
  const plot = { left: 70, right: width - 14, top: 22, bottom: height - 65 };
  const plotWidth = plot.right - plot.left;
  const step = plotWidth / values.length;
  const y = (value: number) => plot.bottom - (value - chart.minimum) / (chart.maximum - chart.minimum) * (plot.bottom - plot.top);
  const zero = y(0);
  const points = values.map((value, index) => ({ x: plot.left + step * (index + 0.5), y: y(value), value }));
  const tickCount = Math.round((chart.maximum - chart.minimum) / chart.major_unit) + 1;
  const display = (value: number) => format.format(Object.is(value, -0) ? 0 : value) + unit;
  return (
    <svg className="ppt-element ppt-chart" style={position} viewBox={`0 0 ${width} ${height}`}
      role="img" aria-label={labels.map((label, index) => `${label} ${display(values[index])}`).join("，")}
      fontFamily={font} fontSize={16} fill={chart.text_color}>
      {Array.from({ length: tickCount }, (_, index) => {
        const value = chart.minimum + index * chart.major_unit;
        return <g key={index}>
          <line x1={plot.left} x2={plot.right} y1={y(value)} y2={y(value)} stroke={chart.grid_color} />
          <text x={plot.left - 9} y={y(value)} dy=".32em" textAnchor="end">{display(value)}</text>
        </g>;
      })}
      {chart.kind === "line" && (
        <polyline points={points.map((point) => `${point.x},${point.y}`).join(" ")}
          fill="none" stroke={color} strokeWidth={3} strokeLinejoin="round" />
      )}
      {points.map((point, index) => {
        const maxChars = Math.max(3, Math.floor((step - 6) / 16));
        const lines = labels[index].match(new RegExp(`.{1,${maxChars}}`, "gu")) ?? [];
        const visible = lines.slice(0, 2);
        if (lines.length > 2) visible[1] = visible[1].slice(0, -1) + "…";
        return <g key={labels[index]}>
          {chart.kind === "line" ? <circle cx={point.x} cy={point.y} r={4.5} fill={color} /> :
            <rect x={point.x - step * 0.27} y={Math.min(point.y, zero)} width={step * 0.54}
              height={Math.max(1, Math.abs(point.y - zero))} fill={color} />}
          <text x={point.x} y={point.value < 0 && chart.kind === "column" ? point.y + 19 : point.y - 9}
            textAnchor="middle" fontWeight={700}>{display(point.value)}</text>
          <text x={point.x} y={plot.bottom + 25} textAnchor="middle">
            <title>{labels[index]}</title>
            {visible.map((line, row) => <tspan key={row} x={point.x} dy={row ? 19 : 0}>{line}</tspan>)}
          </text>
        </g>;
      })}
    </svg>
  );
}
