'use client';
/** Estimated cost, inside the Usage page. Prices are entered by the user; unknown stays unknown. */
import { useQuery, useQueryClient } from '@tanstack/react-query';
import Link from 'next/link';
import { useState } from 'react';

import { formatCount, shortId } from '~/lib/format';
import { lab, money, type CostGroup, type CostReport } from '~/lib/lab';

import { Bars } from './charts';
import { Input, Labelled, Select } from './form';
import { Button, Empty, ErrorNote, Panel, Skeleton, Stats, Tabs } from './ui';

type Bucket = 'day' | 'week' | 'month';
const BUCKETS: { key: Bucket; label: string }[] = [
  { key: 'day', label: 'Daily' },
  { key: 'week', label: 'Weekly' },
  { key: 'month', label: 'Monthly' },
];
const today = () => new Date().toLocaleDateString('en-CA'); // YYYY-MM-DD, local

export function Cost() {
  const client = useQueryClient();
  const [bucket, setBucket] = useState<Bucket>('day');
  const q = useQuery({ queryKey: ['cost', bucket], queryFn: () => lab.cost(bucket), placeholderData: (p) => p, refetchInterval: 15_000 });
  if (q.error && !q.data) return <ErrorNote error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <Skeleton rows={8} />;
  return <CostView report={q.data} bucket={bucket} onBucket={setBucket} onSaved={() => void client.invalidateQueries({ queryKey: ['cost'] })} />;
}

export function CostView({ report, bucket, onBucket, onSaved }: { report: CostReport; bucket: Bucket; onBucket: (b: Bucket) => void; onSaved: () => void }) {
  const t = report.totals;
  const missing = [
    t.calls_without_usage ? `${t.calls_without_usage} calls that reported no usage` : '',
    t.calls_without_price ? `${t.calls_without_price} calls with no price for their date` : '',
  ].filter(Boolean).join(' and ');
  const priced = report.trend.filter((g) => g.estimated_cost != null);
  return (
    <div className="space-y-4">
      <Stats
        items={[
          { label: 'Estimated cost', value: money(t.estimated_cost, report.currency), note: 'estimate, not an invoice' },
          { label: 'Priced calls', value: `${t.priced_calls} of ${t.model_calls}` },
          { label: 'Reported tokens', value: t.total_tokens == null ? 'Unavailable' : formatCount(t.total_tokens), note: 'actual, from the provider' },
          { label: 'Calls without usage', value: t.calls_without_usage },
          { label: 'Calls without a price', value: t.calls_without_price },
          { label: 'Counting since', value: report.tracking_since?.slice(0, 10) ?? '—' },
        ]}
      />
      {missing ? <p className="text-warn">The estimate leaves out {missing}. The real cost is likely higher than shown.</p> : null}
      {report.unpriced_models.length ? <p className="text-warn">No price set for: {report.unpriced_models.join(', ')}.</p> : null}
      {report.budgets.filter((b) => b.state !== 'ok').map((b) => (
        <p key={b.period} role="alert" className={b.state === 'exceeded' ? 'text-bad' : 'text-warn'}>
          {b.state === 'unknown'
            ? b.spent == null
              ? `The ${b.period} budget cannot be checked: its calls have no price or usage.`
              : `The ${b.period} budget cannot be confirmed: ${money(b.spent, report.currency)} of ${money(b.amount, report.currency)} is priced, and ${b.unpriced_calls} calls have no price or usage.`
            : `The ${b.period} budget is ${b.state === 'exceeded' ? 'exceeded' : 'close'}: ${money(b.spent ?? 0, report.currency)} of ${money(b.amount, report.currency)} (${b.percent}%)${b.unpriced_calls ? `, not counting ${b.unpriced_calls} unpriced calls` : ''}.`}
        </p>
      ))}
      <Panel title="Estimated cost over time" action={<Tabs value={bucket} options={BUCKETS} onChange={onBucket} />}>
        <Bars data={priced.map((g) => ({ period: g.key, cost: g.estimated_cost }))} x="period" series={[{ key: 'cost', label: `Estimated ${report.currency}`, color: 'var(--accent)' }]} empty="Nothing can be priced yet. Add a price below." format={(v) => money(v, report.currency)} />
      </Panel>
      <div className="grid gap-4 lg:grid-cols-2">
        <Groups title="By model" groups={report.by_model} currency={report.currency} />
        <Groups title="By agent" groups={report.by_agent} currency={report.currency} />
        <Groups title="By provider" groups={report.by_provider} currency={report.currency} />
        <Groups title="By workflow" groups={report.by_workflow} currency={report.currency} />
      </div>
      <Groups title="By execution (latest 50)" groups={report.by_execution} currency={report.currency} executions />
      <Prices report={report} onSaved={onSaved} />
      <Budgets report={report} onSaved={onSaved} />
    </div>
  );
}

function Groups({ title, groups, currency, executions = false }: { title: string; groups: CostGroup[]; currency: string; executions?: boolean }) {
  return (
    <Panel title={title}>
      {groups.length ? (
        <div className="max-h-96 overflow-auto">
          <table className="data">
            <thead><tr><th>Name</th><th className="num">Calls</th><th className="num">Tokens</th><th className="num">Estimated</th></tr></thead>
            <tbody>
              {groups.map((g) => (
                <tr key={g.key}>
                  <td>{executions && g.key.startsWith('exec_') ? <Link className="font-mono text-xs text-accent" href={`/executions/${g.key}`}>{shortId(g.key)}</Link> : g.key}</td>
                  <td className="num">{g.model_calls}</td>
                  <td className="num">{g.total_tokens == null ? 'Unavailable' : formatCount(g.total_tokens)}</td>
                  <td className="num">
                    {money(g.estimated_cost, currency)}
                    {g.estimated_cost != null && g.priced_calls < g.model_calls ? ' (partial)' : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty title="No model calls yet" />
      )}
    </Panel>
  );
}

function Prices({ report, onSaved }: { report: CostReport; onSaved: () => void }) {
  const blank = { provider: 'gemini', model: '', input: '', output: '', note: '', from: today() };
  const [form, setForm] = useState(blank);
  const [error, setError] = useState<unknown>(null);
  const set = (key: keyof typeof blank) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value });
  const ready = form.model.trim() && form.input !== '' && form.output !== '' && form.note.trim() && form.from;
  const save = async () => {
    setError(null);
    try {
      await lab.addPrice({ provider: form.provider.trim(), model: form.model.trim(), input_per_mtok: Number(form.input), output_per_mtok: Number(form.output), note: form.note.trim(), effective_from: form.from });
      setForm(blank);
      onSaved();
    } catch (e) {
      setError(e);
    }
  };
  return (
    <Panel title="Prices (USD per million tokens)">
      {report.prices.length ? (
        <div className="overflow-x-auto">
          <table className="data">
            <thead><tr><th>Provider / model</th><th className="num">Input</th><th className="num">Output</th><th>In force from</th><th>Source</th><th>Added</th></tr></thead>
            <tbody>
              {report.prices.map((p, i) => (
                <tr key={p.id ?? i}>
                  <td>{p.provider} / {p.model}</td>
                  <td className="num">{p.input_per_mtok}</td>
                  <td className="num">{p.output_per_mtok}</td>
                  <td>{p.effective_from ?? 'Undated (server configuration)'}</td>
                  <td>{p.note}</td>
                  <td>{p.created_at?.slice(0, 10) ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty title="No prices set">The app ships none. Copy them from your provider&apos;s pricing page.</Empty>
      )}
      <div className="grid items-end gap-3 border-t border-line p-4 sm:grid-cols-3 xl:grid-cols-7">
        <Labelled label="Provider"><Input value={form.provider} onChange={set('provider')} /></Labelled>
        <Labelled label="Model"><Input value={form.model} onChange={set('model')} list="priced-models" /></Labelled>
        <Labelled label="Input price"><Input type="number" min={0} step="any" value={form.input} onChange={set('input')} /></Labelled>
        <Labelled label="Output price"><Input type="number" min={0} step="any" value={form.output} onChange={set('output')} /></Labelled>
        <Labelled label="In force from"><Input type="date" value={form.from} onChange={set('from')} /></Labelled>
        <Labelled label="Source of the price"><Input value={form.note} maxLength={300} onChange={set('note')} /></Labelled>
        <datalist id="priced-models">{report.unpriced_models.map((m) => <option key={m} value={m.split(' / ')[1]} />)}</datalist>
        <div><Button variant="primary" disabled={!ready} onClick={() => void save()}>Add price</Button></div>
      </div>
      <p className="px-4 pb-3 text-xs text-muted">
        Earlier entries are kept. Each call uses the price in force on its date; to price older calls, date the entry back. Tokens in a total beyond input and
        output (such as thinking) are priced as output. Discounts, free tiers, caching and search fees are not included.
      </p>
      {error ? <div className="px-4 pb-3"><ErrorNote error={error} /></div> : null}
    </Panel>
  );
}

function Budgets({ report, onSaved }: { report: CostReport; onSaved: () => void }) {
  const [period, setPeriod] = useState('month');
  const [amount, setAmount] = useState('');
  const [warn, setWarn] = useState('80');
  const [error, setError] = useState<unknown>(null);
  const save = async (p: string, value: number) => {
    setError(null);
    try {
      await lab.setBudget({ period: p, amount: value, warn_percent: Number(warn) || 80 });
      setAmount('');
      onSaved();
    } catch (e) {
      setError(e);
    }
  };
  return (
    <Panel title="Budgets (warnings only; nothing is blocked)">
      {report.budgets.length ? (
        <table className="data">
          <thead><tr><th>Period</th><th className="num">Budget</th><th className="num">Estimated so far</th><th className="num">Used</th><th /></tr></thead>
          <tbody>
            {report.budgets.map((b) => (
              <tr key={b.period}>
                <td>Current {b.period}</td>
                <td className="num">{money(b.amount, report.currency)}</td>
                <td className="num">{money(b.spent, report.currency)}</td>
                <td className="num">{b.percent == null ? 'Unknown' : `${b.percent}%`}</td>
                <td><Button variant="ghost" onClick={() => void save(b.period, 0)}>Remove</Button></td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      <div className="flex flex-wrap items-end gap-3 p-4">
        <Labelled label="Period">
          <Select value={period} onChange={(e) => setPeriod(e.target.value)}>
            <option value="day">Day</option>
            <option value="week">Week</option>
            <option value="month">Month</option>
          </Select>
        </Labelled>
        <Labelled label={`Amount (${report.currency})`}><Input type="number" min={0} step="any" value={amount} onChange={(e) => setAmount(e.target.value)} /></Labelled>
        <Labelled label="Warn at (%)"><Input type="number" min={1} max={100} value={warn} onChange={(e) => setWarn(e.target.value)} /></Labelled>
        <Button disabled={!Number(amount)} onClick={() => void save(period, Number(amount))}>Set budget</Button>
      </div>
      {error ? <div className="px-4 pb-3"><ErrorNote error={error} /></div> : null}
    </Panel>
  );
}
