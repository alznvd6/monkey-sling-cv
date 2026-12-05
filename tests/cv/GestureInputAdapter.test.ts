import { describe, expect, it, vi } from 'vitest';
import { GestureInputAdapter } from '../../src/input/GestureInputAdapter';
import type {
  GestureAdapterTelemetry,
  GestureAimTarget,
} from '../../src/input/GestureInputAdapter';
import { cancel, release, state } from './fixtures';

function makeHarness(beginResult = true) {
  const beginGestureAim = vi.fn(() => beginResult);
  const updateGestureDraw = vi.fn();
  const releaseGestureAim = vi.fn();
  const cancelGestureAim = vi.fn();
  const telemetry: GestureAdapterTelemetry[] = [];
  const target: GestureAimTarget = {
    beginGestureAim,
    updateGestureDraw,
    releaseGestureAim,
    cancelGestureAim,
  };
  const adapter = new GestureInputAdapter({
    target,
    onTelemetry: (next) => telemetry.push(next),
  });
  return {
    adapter,
    telemetry,
    beginGestureAim,
    updateGestureDraw,
    releaseGestureAim,
    cancelGestureAim,
  };
}

describe('GestureInputAdapter', () => {
  it('begins a draw once and streams the pulled power and steering', () => {
    const h = makeHarness();

    h.adapter.handleMessage(state(1, { power: 0.3 }));
    expect(h.beginGestureAim).toHaveBeenCalledTimes(1);
    expect(h.updateGestureDraw).toHaveBeenLastCalledWith(0.3, 0, 0);

    h.adapter.handleMessage(state(2, { power: 0.75, steeringX: 0.4 }));
    expect(h.beginGestureAim).toHaveBeenCalledTimes(1);
    expect(h.updateGestureDraw).toHaveBeenLastCalledWith(0.75, 0.4, 0);
    expect(h.adapter.isActive).toBe(true);
  });

  it('never launches from state frames alone', () => {
    const h = makeHarness();
    for (let seq = 1; seq <= 20; seq += 1) {
      h.adapter.handleMessage(state(seq, { power: seq / 20 }));
    }
    expect(h.releaseGestureAim).not.toHaveBeenCalled();
  });

  it('forwards the final pull before releasing exactly once', () => {
    const h = makeHarness();

    h.adapter.handleMessage(state(1, { power: 0.4 }));
    h.adapter.handleMessage(release(2, 0.9, -0.35, 0.6));

    expect(h.updateGestureDraw).toHaveBeenLastCalledWith(0.9, -0.35, 0.6);
    expect(h.releaseGestureAim).toHaveBeenCalledTimes(1);
    expect(h.cancelGestureAim).not.toHaveBeenCalled();
    expect(h.adapter.isActive).toBe(false);
    expect(
      h.releaseGestureAim.mock.invocationCallOrder[0],
    ).toBeGreaterThan(h.updateGestureDraw.mock.invocationCallOrder.at(-1)!);
  });

  it('ignores a release that does not belong to an active draw', () => {
    const h = makeHarness();

    h.adapter.handleMessage(release(1, 0.9, 0));

    expect(h.releaseGestureAim).not.toHaveBeenCalled();
    expect(h.telemetry.at(-1)?.ignoredRelease).toBe(true);
    expect(h.telemetry.at(-1)?.active).toBe(false);
  });

  it('suppresses new draws after a cancel until the service leaves PULLING', () => {
    const h = makeHarness();

    h.adapter.handleMessage(state(1));
    h.adapter.handleMessage(cancel(2, 'tracking lost'));

    expect(h.cancelGestureAim).toHaveBeenCalledTimes(1);
    expect(h.adapter.isActive).toBe(false);
    expect(h.adapter.isSuppressed).toBe(true);

    h.adapter.handleMessage(state(3));
    expect(h.beginGestureAim).toHaveBeenCalledTimes(1);
    expect(h.adapter.isActive).toBe(false);

    h.adapter.handleMessage(release(4));
    expect(h.releaseGestureAim).not.toHaveBeenCalled();

    h.adapter.handleMessage(state(5, { phase: 'IDLE' }));
    expect(h.adapter.isSuppressed).toBe(false);

    h.adapter.handleMessage(state(6));
    expect(h.beginGestureAim).toHaveBeenCalledTimes(2);
    expect(h.adapter.isActive).toBe(true);
  });

  it('treats a missing release (PULLING -> IDLE) as a cancel, never a shot', () => {
    const h = makeHarness();

    h.adapter.handleMessage(state(1));
    h.adapter.handleMessage(state(2, { phase: 'IDLE' }));

    expect(h.cancelGestureAim).toHaveBeenCalledTimes(1);
    expect(h.releaseGestureAim).not.toHaveBeenCalled();
    expect(h.adapter.isSuppressed).toBe(false);
  });

  it('stays idle when the slingshot refuses to begin a draw', () => {
    const h = makeHarness(false);

    h.adapter.handleMessage(state(1));
    expect(h.beginGestureAim).toHaveBeenCalledTimes(1);
    expect(h.updateGestureDraw).not.toHaveBeenCalled();
    expect(h.adapter.isActive).toBe(false);

    h.adapter.handleMessage(release(2));
    expect(h.releaseGestureAim).not.toHaveBeenCalled();
  });

  it('cancelActive() stops an owned draw and blocks the pending release', () => {
    const h = makeHarness();

    h.adapter.handleMessage(state(1));
    h.adapter.cancelActive();
    expect(h.cancelGestureAim).toHaveBeenCalledTimes(1);
    expect(h.adapter.isActive).toBe(false);
    expect(h.adapter.isSuppressed).toBe(true);

    h.adapter.handleMessage(release(2));
    expect(h.releaseGestureAim).not.toHaveBeenCalled();
    expect(h.telemetry.at(-1)?.ignoredRelease).toBe(true);
  });

  it('does not cancel or suppress on non-PULLING frames while idle', () => {
    const h = makeHarness();

    h.adapter.handleMessage(state(1, { phase: 'WAIT_FOR_OPEN_PALM' }));

    expect(h.beginGestureAim).not.toHaveBeenCalled();
    expect(h.cancelGestureAim).not.toHaveBeenCalled();
    expect(h.adapter.isSuppressed).toBe(false);
  });

  it('publishes telemetry with zeroed pull values outside PULLING', () => {
    const h = makeHarness();

    h.adapter.handleMessage(state(1, { power: 0.6, steeringX: 0.5, phase: 'PULLING' }));
    expect(h.telemetry.at(-1)).toMatchObject({
      active: true,
      phase: 'PULLING',
      power: 0.6,
      steeringX: 0.5,
    });

    h.adapter.handleMessage(
      state(2, { power: 0.7, steeringX: 0.8, phase: 'RELEASE' }),
    );
    expect(h.telemetry.at(-1)).toMatchObject({
      active: false,
      phase: 'RELEASE',
      power: 0,
      steeringX: 0,
    });
  });

  it('forwards optional calibration diagnostics into telemetry', () => {
    const h = makeHarness();

    h.adapter.handleMessage(
      state(1, {
        calibrating: true,
        calibrationStep: 'DEPTH',
        depthRatio: 0.82,
        elevation: 0.3,
        lateral: -0.4,
        fps: 24.5,
        processingMs: 31,
      }),
    );

    expect(h.telemetry.at(-1)).toMatchObject({
      calibrating: true,
      calibrationStep: 'DEPTH',
      depthRatio: 0.82,
      elevation: 0.3,
      lateral: -0.4,
      fps: 24.5,
      processingMs: 31,
    });
  });
});
