import { FIXED_TIMESTEP, MAX_FRAME_DELTA, MAX_STEPS_PER_FRAME } from '../core/GameLoop';

export const PHYSICS_CONFIG = {
  fixedTimeStep: FIXED_TIMESTEP,
  maxSubSteps: MAX_STEPS_PER_FRAME,
  maxFrameDelta: MAX_FRAME_DELTA,
  gravity: { x: 0, y: -9.81, z: 0 },
  solverIterations: 8,
  ground: {
    halfExtents: { x: 32, y: 0.75, z: 24 },
  },
  projectile: {
    radius: 0.42,
    linearDamping: 0.02,
    angularDamping: 0.08,
    ccd: true,
  },
  testLauncher: {
    velocity: { x: 40, y: 7, z: 0 },
    maxProjectiles: 3,
  },
} as const;

export interface MaterialPreset {
  density: number;
  friction: number;
  restitution: number;
}

export const MATERIAL_PRESETS = {
  wood: { density: 250, friction: 0.7, restitution: 0.05 },
  crate: { density: 180, friction: 0.65, restitution: 0.06 },
  stone: { density: 700, friction: 0.85, restitution: 0.02 },
  ground: { density: 1000, friction: 0.9, restitution: 0 },
  projectile: { density: 450, friction: 0.55, restitution: 0.25 },
} as const satisfies Record<string, MaterialPreset>;

export type PhysicsMaterialName = keyof typeof MATERIAL_PRESETS;
