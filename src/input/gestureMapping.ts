import { SLINGSHOT_TUNING } from '../gameplay/SlingshotConfig';
import type { SlingshotTuning } from '../gameplay/SlingshotConfig';

export interface GestureDrawOffset {
  /** Offset from the slingshot rest anchor, in world units. */
  x: number;
  y: number;
  z: number;
  back: number;
}

function clamp(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) {
    return 0;
  }
  return Math.min(max, Math.max(min, value));
}

/**
 * Converts normalized CV output into the existing slingshot draw volume.
 *
 * power 0..1 -> 0..maxDraw backwards. steeringX -1..1 -> fixed lateral range;
 * steeringY +1 is up (the pouch is pulled down), and is always zero unless the
 * Python service enables vertical aim. The controller applies the same cone
 * and volume constraints as pointer input, so both input modes share physics.
 */
export function mapGestureToOffset(
  power: number,
  steeringX: number,
  steeringY: number,
  tuning: SlingshotTuning = SLINGSHOT_TUNING,
): GestureDrawOffset {
  const normalizedPower = clamp(power, 0, 1);
  const xSteer = clamp(steeringX, -1, 1);
  const ySteer = clamp(steeringY, -1, 1);
  const back = normalizedPower * tuning.maxDraw;
  const y =
    ySteer >= 0
      ? -ySteer * tuning.maxVerticalDown
      : -ySteer * tuning.maxVerticalUp;
  return {
    x: -back,
    y,
    z: xSteer * tuning.maxLateral,
    back,
  };
}
