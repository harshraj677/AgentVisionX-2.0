'use client';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

import { Empty } from './ui';

export interface Series {
  key: string;
  label: string;
  color: string;
}

/** A plain bar chart of real values. With no data it says so; it never draws a placeholder shape. */
export function Bars({
  data,
  x,
  series,
  empty,
  stacked = false,
  format,
}: {
  data: object[];
  x: string;
  series: Series[];
  empty: string;
  stacked?: boolean;
  format?: (v: number) => string;
}) {
  if (!data.length) return <Empty title="No data yet">{empty}</Empty>;
  const axis = { stroke: 'var(--muted)', fontSize: 12, tickLine: false } as const;
  return (
    <div className="h-60 p-3" role="img" aria-label={`Bar chart: ${series.map((s) => s.label).join(', ')}`}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--line)" />
          <XAxis dataKey={x} {...axis} />
          <YAxis {...axis} axisLine={false} width={56} allowDecimals={false} tickFormatter={format} />
          <Tooltip
            cursor={{ fill: 'var(--subtle)' }}
            contentStyle={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 6, color: 'var(--ink)' }}
            formatter={(v) => (format && typeof v === 'number' ? format(v) : String(v))}
          />
          {series.length > 1 ? <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} /> : null}
          {series.map((s) => (
            <Bar key={s.key} dataKey={s.key} name={s.label} fill={s.color} stackId={stacked ? 'a' : undefined} maxBarSize={36} isAnimationActive={false} />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
