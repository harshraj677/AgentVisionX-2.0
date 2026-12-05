'use client';
import { useParams } from 'next/navigation';

import { ReplayView } from '~/components/replay';

export default function ReplayRun() {
  const { id } = useParams<{ id: string }>();
  return <ReplayView key={id} executionId={id} />;
}
