'use client';
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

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

/** A line (or filled area) of real values. `tip` names each point in the tooltip, e.g. with an execution id. */
export function Trend({
  data,
  x,
  y,
  label,
  empty,
  area = false,
  format = String,
  tip,
}: {
  data: Record<string, string | number>[];
  x: string;
  y: string;
  label: string;
  empty: string;
  area?: boolean;
  format?: (v: number) => string;
  tip?: (row: Record<string, string | number>) => string;
}) {
  if (!data.length) return <Empty title="No data yet">{empty}</Empty>;
  const axis = { stroke: 'var(--muted)', fontSize: 12, tickLine: false } as const;
  const common = (
    <>
      <CartesianGrid vertical={false} stroke="var(--line)" />
      <XAxis dataKey={x} {...axis} minTickGap={24} />
      <YAxis {...axis} axisLine={false} width={56} tickFormatter={format} />
      <Tooltip
        cursor={{ stroke: 'var(--line)' }}
        contentStyle={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 6, color: 'var(--ink)', fontSize: 12 }}
        labelFormatter={(l, items) => (tip && items?.[0] ? tip(items[0].payload) : String(l))}
        formatter={(v) => [typeof v === 'number' ? format(v) : String(v), label]}
      />
    </>
  );
  return (
    <div className="h-56 p-3" role="img" aria-label={`${area ? 'Area' : 'Line'} chart: ${label}`}>
      <ResponsiveContainer width="100%" height="100%">
        {area ? (
          <AreaChart data={data} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
            {common}
            <Area type="linear" dataKey={y} name={label} stroke="var(--accent)" fill="var(--accent-soft)" strokeWidth={2} isAnimationActive={false} connectNulls={false} />
          </AreaChart>
        ) : (
          <LineChart data={data} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
            {common}
            <Line type="linear" dataKey={y} name={label} stroke="var(--accent)" strokeWidth={2} dot={{ r: 2.5 }} isAnimationActive={false} />
          </LineChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}
