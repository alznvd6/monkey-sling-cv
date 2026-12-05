/**
 * Camera-space limits for the three-axis CV aim, shared by the mapping, the
 * slingshot controller, and the diagnostic panel.
 *
 * steeringY -1..1 maps to elevation through `pitchDegForSteering()`:
 * -1 = pitchMinDeg, 0 = neutralPitchDeg, +1 = pitchMaxDeg. The mapping is
 * piecewise around the neutral angle so the engage point keeps the tuned
 * launch arc while an upward pull can also aim below the horizon (the inverse
 * slingshot contract: pull down -> shoot up, pull up -> shoot down).
 * steeringX -1..1 maps to yaw -yawMaxDeg..+yawMaxDeg, where +yaw turns toward
 * world +Z (the player's right). The ranges were widened with the
 * frame-normalised input mapping so a hand travelling across the usable camera
 * area produces a meaningfully wide fan of shots. Keep these in sync with
 * `CV_CONTROL_CONFIG` in tools/gesture_control/config.py.
 */
export const CV_AIM_TUNING = {
  /** Lowest hand height: a slightly downward shot. */
  pitchMinDeg: -8,
  /** Engage height (steeringY 0): the tuned neutral launch angle. */
  neutralPitchDeg: 16,
  /** Highest hand height: maximum ballistic arc. */
  pitchMaxDeg: 32,
  /** Full lateral hand travel: maximum turn toward either side. */
  yawMaxDeg: 22,
} as const;

export type CVAimTuning = typeof CV_AIM_TUNING;
