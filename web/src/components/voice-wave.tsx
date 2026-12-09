'use client';
/** Bars that show the app is listening or speaking. They are a state indicator, not a plot of the audio. */
export function Wave({ tone }: { tone: 'listening' | 'speaking' }) {
  return (
    <span aria-hidden className="flex h-5 items-center gap-0.5">
      {[0, 1, 2, 3, 4, 5, 6].map((i) => (
        <span key={i} className={`voice-bar w-0.5 rounded-full ${tone === 'listening' ? 'bg-accent' : 'bg-accent/60'}`} style={{ animationDelay: `${i * 90}ms` }} />
      ))}
    </span>
  );
}
