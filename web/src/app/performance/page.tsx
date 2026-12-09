import { redirect } from 'next/navigation';

/** Folded into Activity & Agents. */
export default function PerformanceRedirect() {
  redirect('/activity?tab=performance');
}
