/**
 * Camera-space limits for the three-axis CV aim, shared by the mapping, the
 * slingshot controller, and the diagnostic panel.
 *
 * steeringY -1..1 maps to elevation pitchMinDeg..pitchMaxDeg; steeringX -1..1
 * maps to yaw -yawMaxDeg..+yawMaxDeg, where +yaw turns toward world +Z (the
 * shooter's right). Keep these in sync with `CV_CONTROL_CONFIG` in
 * tools/gesture_control/config.py.
 */
export const CV_AIM_TUNING = {
  /** Lowest hand height: near-horizontal shot. */
  pitchMinDeg: 0,
  /** Highest hand height: maximum ballistic arc. */
  pitchMaxDeg: 30,
  /** Full lateral hand travel: maximum turn toward either side. */
  yawMaxDeg: 18,
} as const;

export type CVAimTuning = typeof CV_AIM_TUNING;
