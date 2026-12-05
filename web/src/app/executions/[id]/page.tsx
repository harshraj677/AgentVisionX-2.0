'use client';
import { useParams } from 'next/navigation';

import { Trace } from '~/components/trace';

export default function ExecutionTrace() {
  const { id } = useParams<{ id: string }>();
  return <Trace key={id} executionId={id} />;
}
