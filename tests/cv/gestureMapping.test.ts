import { describe, expect, it } from 'vitest';
import { mapGestureToAim } from '../../src/input/gestureMapping';
import { CV_AIM_TUNING } from '../../src/gameplay/CVAimConfig';
import { SLINGSHOT_TUNING } from '../../src/gameplay/SlingshotConfig';

const RAD = Math.PI / 180;

describe('mapGestureToAim', () => {
  it('maps power to speed and draw distance, independent of aim', () => {
    const rest = mapGestureToAim(0, 0, -1);
    expect(rest.power).toBe(0);
    expect(rest.speed).toBe(SLINGSHOT_TUNING.minSpeed);
    expect(rest.offset.back).toBe(0);
    expect(rest.offset.x).toBeCloseTo(0, 9);
    // A full upward pull is the lowest pitch, so the speed only loses its
    // small vertical component (the angle never changes the speed itself).
    expect(rest.velocity.x).toBeCloseTo(
      SLINGSHOT_TUNING.minSpeed * Math.cos(CV_AIM_TUNING.pitchMinDeg * RAD),
      9,
    );

    const lowestForward = Math.cos(CV_AIM_TUNING.pitchMinDeg * RAD);
    const half = mapGestureToAim(0.5, 0, -1);
    expect(half.offset.back).toBe(SLINGSHOT_TUNING.maxDraw / 2);
    expect(half.offset.x).toBeCloseTo(
      -(SLINGSHOT_TUNING.maxDraw / 2) * lowestForward,
      9,
    );
    expect(half.speed).toBe(
      SLINGSHOT_TUNING.minSpeed +
        0.5 * (SLINGSHOT_TUNING.maxSpeed - SLINGSHOT_TUNING.minSpeed),
    );

    const full = mapGestureToAim(1, 0, -1);
    expect(full.offset.back).toBe(SLINGSHOT_TUNING.maxDraw);
    expect(full.offset.x).toBeCloseTo(-SLINGSHOT_TUNING.maxDraw * lowestForward, 9);
    expect(full.speed).toBe(SLINGSHOT_TUNING.maxSpeed);
  });

  it('maps steeringY to an inverse pitch that can aim below the horizon', () => {
    const lowest = mapGestureToAim(0.5, 0, -1);
    expect(lowest.pitchDeg).toBe(CV_AIM_TUNING.pitchMinDeg);
    expect(lowest.pitchDeg).toBeLessThan(0);
    expect(lowest.direction.y).toBeCloseTo(
      Math.sin(CV_AIM_TUNING.pitchMinDeg * RAD),
      6,
    );
    expect(lowest.velocity.y).toBeLessThan(0);

    const neutral = mapGestureToAim(0.5, 0, 0);
    expect(neutral.pitchDeg).toBe(CV_AIM_TUNING.neutralPitchDeg);
    expect(neutral.velocity.y).toBeGreaterThan(0);

    const high = mapGestureToAim(0.5, 0, 1);
    expect(high.pitchDeg).toBe(CV_AIM_TUNING.pitchMaxDeg);
    expect(high.direction.y).toBeCloseTo(
      Math.sin(CV_AIM_TUNING.pitchMaxDeg * RAD),
      6,
    );
    expect(high.velocity.y).toBeGreaterThan(0);
    expect(high.offset.y).toBeLessThan(0);
  });

  it('maps steeringX to yaw with +Z as the shooter right', () => {
    const right = mapGestureToAim(0.5, 1, -1);
    expect(right.yawDeg).toBe(CV_AIM_TUNING.yawMaxDeg);
    expect(right.direction.z).toBeGreaterThan(0);
    expect(right.velocity.z).toBeGreaterThan(0);
    expect(right.offset.z).toBeLessThan(0);

    const left = mapGestureToAim(0.5, -1, -1);
    expect(left.yawDeg).toBe(-CV_AIM_TUNING.yawMaxDeg);
    expect(left.direction.z).toBeLessThan(0);

    const centre = mapGestureToAim(0.5, 0, -1);
    expect(centre.yawDeg).toBe(0);
    expect(centre.direction.z).toBeCloseTo(0, 6);
  });

  it('keeps axes independent', () => {
    const base = mapGestureToAim(0.7, 0, 0);
    const high = mapGestureToAim(0.7, 0, 1);
    const right = mapGestureToAim(0.7, 1, 0);
    expect(high.speed).toBeCloseTo(base.speed, 9);
    expect(right.speed).toBeCloseTo(base.speed, 9);
    expect(high.yawDeg).toBe(base.yawDeg);
    expect(right.pitchDeg).toBe(base.pitchDeg);

    const shallow = mapGestureToAim(0.2, 1, 1);
    const deep = mapGestureToAim(1, 1, 1);
    expect(deep.pitchDeg).toBeCloseTo(shallow.pitchDeg, 9);
    expect(deep.yawDeg).toBeCloseTo(shallow.yawDeg, 9);
    expect(deep.speed).toBeGreaterThan(shallow.speed);
  });

  it('launches opposite the pull in all four diagonals (world velocity)', () => {
    // Contract from the CV service: +steeringX means aim toward world +Z (the
    // player's right) and +steeringY means a higher pitch. A left/down pull
    // arrives as +/+, so the projectile must leave right and up.
    const neutral = mapGestureToAim(0.7, 0, 0);
    const downLeftPull = mapGestureToAim(0.7, 0.8, 0.9);
    expect(downLeftPull.velocity.z).toBeGreaterThan(0);
    expect(downLeftPull.velocity.y).toBeGreaterThan(neutral.velocity.y);

    const downRightPull = mapGestureToAim(0.7, -0.8, 0.9);
    expect(downRightPull.velocity.z).toBeLessThan(0);
    expect(downRightPull.velocity.y).toBeGreaterThan(neutral.velocity.y);

    // The arc includes a small below-horizon range, so an upward pull really
    // launches down instead of only flattening to horizontal.
    const upLeftPull = mapGestureToAim(0.7, 0.8, -0.9);
    expect(upLeftPull.velocity.z).toBeGreaterThan(0);
    expect(upLeftPull.velocity.y).toBeLessThan(neutral.velocity.y);
    expect(upLeftPull.pitchDeg).toBeLessThan(0);
    expect(upLeftPull.pitchDeg).toBeGreaterThanOrEqual(CV_AIM_TUNING.pitchMinDeg);

    const upRightPull = mapGestureToAim(0.7, -0.8, -0.9);
    expect(upRightPull.velocity.z).toBeLessThan(0);
    expect(upRightPull.velocity.y).toBeLessThan(neutral.velocity.y);

    // The visual draw always mirrors the launch, so bands and trajectory agree.
    for (const aim of [downLeftPull, downRightPull, upLeftPull, upRightPull]) {
      expect(aim.offset.x).toBeCloseTo(-aim.direction.x * aim.offset.back, 9);
      expect(aim.offset.y).toBeCloseTo(-aim.direction.y * aim.offset.back, 9);
      expect(aim.offset.z).toBeCloseTo(-aim.direction.z * aim.offset.back, 9);
    }
  });

  it('builds a unit direction whose velocity and pouch offset agree', () => {
    const aim = mapGestureToAim(0.63, -0.4, 0.25);
    const length = Math.hypot(
      aim.direction.x,
      aim.direction.y,
      aim.direction.z,
    );
    expect(length).toBeCloseTo(1, 9);
    expect(aim.velocity.x).toBeCloseTo(aim.direction.x * aim.speed, 9);
    expect(aim.velocity.y).toBeCloseTo(aim.direction.y * aim.speed, 9);
    expect(aim.velocity.z).toBeCloseTo(aim.direction.z * aim.speed, 9);
    expect(aim.offset.x).toBeCloseTo(-aim.direction.x * aim.offset.back, 9);
    expect(aim.offset.y).toBeCloseTo(-aim.direction.y * aim.offset.back, 9);
    expect(aim.offset.z).toBeCloseTo(-aim.direction.z * aim.offset.back, 9);
    const draw = Math.hypot(aim.offset.x, aim.offset.y, aim.offset.z);
    expect(draw).toBeCloseTo(aim.offset.back, 9);
  });

  it('clamps out-of-range input and neutralises non-finite values', () => {
    const high = mapGestureToAim(5, 5, 5);
    expect(high.power).toBe(1);
    expect(high.steeringX).toBe(1);
    expect(high.steeringY).toBe(1);
    expect(high.speed).toBe(SLINGSHOT_TUNING.maxSpeed);
    expect(high.pitchDeg).toBe(CV_AIM_TUNING.pitchMaxDeg);
    expect(high.yawDeg).toBe(CV_AIM_TUNING.yawMaxDeg);

    const low = mapGestureToAim(-5, -5, -5);
    expect(low.power).toBe(0);
    expect(low.steeringX).toBe(-1);
    expect(low.steeringY).toBe(-1);
    expect(low.speed).toBe(SLINGSHOT_TUNING.minSpeed);

    const neutral = mapGestureToAim(
      Number.NaN,
      Number.POSITIVE_INFINITY,
      Number.NaN,
    );
    expect(neutral.power).toBe(0);
    expect(neutral.steeringX).toBe(0);
    expect(neutral.steeringY).toBe(0);
    expect(neutral.offset.back).toBe(0);
    expect(neutral.pitchDeg).toBe(CV_AIM_TUNING.neutralPitchDeg);
  });
});
