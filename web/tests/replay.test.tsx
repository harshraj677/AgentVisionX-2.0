// Replay logic and view. MOCKED: the events are a recording of the real orchestrator running with a fake AI model.
import { readFileSync } from 'node:fs';
import path from 'node:path';

import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, test, vi } from 'vitest';

import type { ExecutionEvent, ExecutionSnapshot } from '@/types/execution';

import { Player } from '~/components/replay';
import { buildReplay, delayBefore, positionOfStep } from '~/lib/replay';

const { final, events } = JSON.parse(readFileSync(path.resolve(__dirname, 'fixtures/replay.json'), 'utf8')) as {
  final: ExecutionSnapshot;
  events: ExecutionEvent[];
};

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  Object.assign(window, { DOMMatrixReadOnly: class { m22 = 1; } });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('replay', () => {
  const replay = buildReplay(final, events);

  test('rebuilds the recorded run exactly, starting with nothing done and no agents', () => {
    expect(replay.complete).toBe(true);
    expect(replay.frames).toHaveLength(events.length + 1);
    expect(replay.frames[0].nodes.every((n) => n.status === 'pending' && !n.agent_id)).toBe(true);
    const last = replay.frames.at(-1)!;
    expect(last.nodes).toEqual(final.nodes);
    expect([last.status, last.duration_ms, last.usage, last.result]).toEqual([final.status, final.duration_ms, final.usage, final.result]);
    expect(last.logs).toEqual(final.logs);
  });

  test('stops at a missing event and says so', () => {
    const broken = buildReplay(final, events.filter((e) => e.seq !== 5));
    expect(broken.complete).toBe(false);
    expect(broken.frames).toHaveLength(5);
  });

  test('jumps to the point where a step started', () => {
    const id = final.nodes.find((n) => n.agent_id === 'writing')!.id;
    const frame = replay.frames[positionOfStep(replay, id)];
    expect(frame.nodes.find((n) => n.id === id)!.status).toBe('running');
  });

  test('playback delay follows the speed and is bounded', () => {
    expect(delayBefore(replay, 1, 10)).toBeGreaterThanOrEqual(60);
    expect(delayBefore(replay, 1, 0.5)).toBeLessThanOrEqual(6000);
  });

  test('plays, pauses and restarts without any network request', () => {
    const fetch = vi.fn();
    vi.stubGlobal('fetch', fetch);
    vi.useFakeTimers();
    render(<Player final={final} events={events} />);
    const position = () => (screen.getByLabelText('Position in the recorded events') as HTMLInputElement).value;
    fireEvent.click(screen.getByRole('button', { name: 'Play' }));
    for (let i = 0; i < 3; i++) act(() => void vi.advanceTimersByTime(6000));
    expect(position()).toBe('3');
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }));
    act(() => void vi.advanceTimersByTime(60_000));
    expect(position()).toBe('3');
    fireEvent.click(screen.getByRole('button', { name: 'Restart' }));
    expect(position()).toBe('0');
    expect(screen.getByText(/nothing is run again/)).toBeTruthy();
    expect(fetch).not.toHaveBeenCalled();
  });
});
