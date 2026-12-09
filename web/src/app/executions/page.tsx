import { redirect } from 'next/navigation';

/** Folded into Activity & Agents. */
export default function ExecutionsRedirect() {
  redirect('/activity?tab=history');
}
