'use client';
/** The standalone trace page (/executions/[id]): the same execution panel Chat embeds, opened. */
import { ExecutionPanel } from './execution-panel';

export { NodeDetail } from './execution-panel';

export function Trace({ executionId }: { executionId: string }) {
  return <ExecutionPanel executionId={executionId} defaultOpen />;
}
