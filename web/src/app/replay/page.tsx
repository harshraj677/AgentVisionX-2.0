import { redirect } from 'next/navigation';

/** Folded into Activity & Agents. */
export default function ReplayPickerRedirect() {
  redirect('/activity?tab=replay');
}
