export type CameraMode = 'side' | 'isometric' | 'orbit' | 'pov';

export interface CameraPreset {
  readonly position: readonly [number, number, number];
  readonly target: readonly [number, number, number];
  readonly fov: number;
  readonly adaptive?: boolean;
}

export const DEFAULT_CAMERA_MODE: CameraMode = 'side';

export const CAMERA_MODE_LABELS: Record<CameraMode, string> = {
  side: 'Side',
  isometric: 'Isometric',
  orbit: 'Orbit',
  pov: 'POV',
};

export const CAMERA_PRESETS: Record<CameraMode, CameraPreset> = {
  side: {
    position: [0.5, 7.2, 34],
    target: [2.4, 4.7, 0],
    fov: 40,
    adaptive: true,
  },
  isometric: {
    position: [27.6, 29.5, 29.6],
    target: [1, 3.8, 0],
    fov: 42,
    adaptive: true,
  },
  orbit: {
    position: [26, 16, 36],
    target: [1, 3.8, 0],
    fov: 45,
    adaptive: true,
  },
  pov: {
    position: [-22, 6.1, 0],
    target: [11, 5, 0],
    fov: 60,
    adaptive: true,
  },
};

export const ORBIT_SETTINGS = {
  minDistance: 20,
  maxDistance: 85,
  minPolarAngle: 0.32,
  maxPolarAngle: 1.45,
  dampingFactor: 0.075,
  rotateSpeed: 0.7,
  zoomSpeed: 0.8,
} as const;
