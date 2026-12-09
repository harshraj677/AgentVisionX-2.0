import { redirect } from 'next/navigation';

/** Folded into Activity & Agents. */
export default function AgentsRedirect() {
  redirect('/activity?tab=agents');
}
