import { describe, expect, it } from 'vitest';
import { mapGestureToOffset } from '../../src/input/gestureMapping';
import { SLINGSHOT_TUNING } from '../../src/gameplay/SlingshotConfig';

describe('mapGestureToOffset', () => {
  it('maps power to a backwards draw along the firing axis', () => {
    const rest = mapGestureToOffset(0, 0, 0);
    expect(rest.back).toBe(0);
    expect(Math.abs(rest.x)).toBe(0);
    expect(Math.abs(rest.y)).toBe(0);
    expect(rest.z).toBe(0);

    const half = mapGestureToOffset(0.5, 0, 0);
    expect(half.back).toBe(SLINGSHOT_TUNING.maxDraw / 2);
    expect(half.x).toBe(-SLINGSHOT_TUNING.maxDraw / 2);

    const full = mapGestureToOffset(1, 0, 0);
    expect(full.back).toBe(SLINGSHOT_TUNING.maxDraw);
    expect(full.x).toBe(-SLINGSHOT_TUNING.maxDraw);
  });

  it('maps steeringX to lateral travel with the right sign', () => {
    expect(mapGestureToOffset(0.5, 1, 0).z).toBe(SLINGSHOT_TUNING.maxLateral);
    expect(mapGestureToOffset(0.5, -1, 0).z).toBe(-SLINGSHOT_TUNING.maxLateral);
    expect(mapGestureToOffset(0.5, 0.5, 0).z).toBe(
      SLINGSHOT_TUNING.maxLateral / 2,
    );
  });

  it('maps steeringY so pulling up aims up', () => {
    expect(mapGestureToOffset(0.5, 0, 1).y).toBe(
      -SLINGSHOT_TUNING.maxVerticalDown,
    );
    expect(mapGestureToOffset(0.5, 0, -1).y).toBe(SLINGSHOT_TUNING.maxVerticalUp);
    expect(Math.abs(mapGestureToOffset(0.5, 0, 0).y)).toBe(0);
    expect(mapGestureToOffset(0.5, 0, 0.5).y).toBe(
      -SLINGSHOT_TUNING.maxVerticalDown / 2,
    );
  });

  it('clamps out-of-range input instead of trusting the service', () => {
    const high = mapGestureToOffset(5, 5, 5);
    expect(high.back).toBe(SLINGSHOT_TUNING.maxDraw);
    expect(high.x).toBe(-SLINGSHOT_TUNING.maxDraw);
    expect(high.y).toBe(-SLINGSHOT_TUNING.maxVerticalDown);
    expect(high.z).toBe(SLINGSHOT_TUNING.maxLateral);

    const low = mapGestureToOffset(-5, -5, -5);
    expect(low.back).toBe(0);
    expect(Math.abs(low.x)).toBe(0);
    expect(low.y).toBe(SLINGSHOT_TUNING.maxVerticalUp);
    expect(low.z).toBe(-SLINGSHOT_TUNING.maxLateral);
  });

  it('treats non-finite values as neutral', () => {
    const neutral = mapGestureToOffset(
      Number.NaN,
      Number.POSITIVE_INFINITY,
      Number.NaN,
    );
    expect(neutral.back).toBe(0);
    expect(Math.abs(neutral.x)).toBe(0);
    expect(Math.abs(neutral.y)).toBe(0);
    expect(neutral.z).toBe(0);
  });
});
