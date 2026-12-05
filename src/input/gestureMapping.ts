import { CV_AIM_TUNING } from '../gameplay/CVAimConfig';
import type { CVAimTuning } from '../gameplay/CVAimConfig';
import { SLINGSHOT_TUNING } from '../gameplay/SlingshotConfig';
import type { SlingshotTuning } from '../gameplay/SlingshotConfig';

export interface GestureDrawOffset {
  /** Offset from the slingshot rest anchor, in world units. */
  x: number;
  y: number;
  z: number;
  back: number;
}

export interface GestureAim {
  /** Clamped normalised depth input. */
  power: number;
  /** Clamped normalised lateral input (+1 = aim toward world +Z). */
  steeringX: number;
  /** Clamped normalised vertical input (+1 = highest elevation). */
  steeringY: number;
  pitchDeg: number;
  yawDeg: number;
  /** Launch speed in m/s (power controls speed, never the aim angles). */
  speed: number;
  /** Unit launch direction in world space (forward is +X, up is +Y). */
  direction: { x: number; y: number; z: number };
  velocity: { x: number; y: number; z: number };
  /** Visual pouch offset opposite the launch direction. */
  offset: GestureDrawOffset;
}

function clamp(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) {
    return 0;
  }
  return Math.min(max, Math.max(min, value));
}

/**
 * Elevation angle for a normalised vertical steering value.
 *
 * The mapping is piecewise around the engage-neutral angle: positive steering
 * (a downward pull) raises the arc to `pitchMaxDeg`, while negative steering
 * (an upward pull) lowers it through horizontal to `pitchMinDeg`. Keeping the
 * neutral angle fixed means adding the below-horizon half does not change the
 * launch arc of any shot that has steeringY >= 0.
 *
 * Shared by the aim mapping and the input panel so the displayed pitch can
 * never disagree with the shot.
 */
export function pitchDegForSteering(
  steeringY: number,
  aim: CVAimTuning = CV_AIM_TUNING,
): number {
  const steer = clamp(steeringY, -1, 1);
  const neutral = clamp(aim.neutralPitchDeg, aim.pitchMinDeg, aim.pitchMaxDeg);
  const span = steer >= 0 ? aim.pitchMaxDeg - neutral : neutral - aim.pitchMinDeg;
  return neutral + steer * span;
}

/**
 * Converts the three independent CV axes into an exact 3D launch.
 *
 * - power 0..1 sets speed only (minSpeed..maxSpeed).
 * - steeringY -1..1 sets elevation through `pitchDegForSteering()`.
 * - steeringX -1..1 sets yaw -yawMaxDeg..+yawMaxDeg (+ = world +Z).
 *
 * The launch direction is built directly from pitch and yaw, so depth cannot
 * leak into the aim and the vertical axis cannot alter the power. The returned
 * visual pouch offset is the aim direction scaled by the drawn distance, which
 * keeps the bands consistent with the actual shot.
 */
export function mapGestureToAim(
  power: number,
  steeringX: number,
  steeringY: number,
  tuning: SlingshotTuning = SLINGSHOT_TUNING,
  aim: CVAimTuning = CV_AIM_TUNING,
): GestureAim {
  const normalizedPower = clamp(power, 0, 1);
  const xSteer = clamp(steeringX, -1, 1);
  const ySteer = clamp(steeringY, -1, 1);

  const pitchDeg = pitchDegForSteering(ySteer, aim);
  const yawDeg = xSteer * aim.yawMaxDeg;
  const pitch = (pitchDeg * Math.PI) / 180;
  const yaw = (yawDeg * Math.PI) / 180;
  const cosPitch = Math.cos(pitch);

  const direction = {
    x: cosPitch * Math.cos(yaw),
    y: Math.sin(pitch),
    z: cosPitch * Math.sin(yaw),
  };
  const speed =
    tuning.minSpeed +
    Math.pow(normalizedPower, tuning.powerExponent) *
      (tuning.maxSpeed - tuning.minSpeed);
  const back = normalizedPower * tuning.maxDraw;

  return {
    power: normalizedPower,
    steeringX: xSteer,
    steeringY: ySteer,
    pitchDeg,
    yawDeg,
    speed,
    direction,
    velocity: {
      x: direction.x * speed,
      y: direction.y * speed,
      z: direction.z * speed,
    },
    offset: {
      x: -direction.x * back,
      y: -direction.y * back,
      z: -direction.z * back,
      back,
    },
  };
}
