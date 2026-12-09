import { Suspense } from 'react';

import { Activity } from '~/components/activity';

export default function ActivityPage() {
  return (
    <Suspense>
      <Activity />
    </Suspense>
  );
}
