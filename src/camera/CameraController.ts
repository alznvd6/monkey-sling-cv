import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CAMERA_PRESETS, DEFAULT_CAMERA_MODE, ORBIT_SETTINGS } from './cameraPresets';
import type { CameraMode, CameraPreset } from './cameraPresets';

const TRANSITION_DURATION = 0.9;
const FRAMING_ASPECT = 16 / 9;
const MAX_ADAPTIVE_FOV = 74;
const BOUNDS_MARGIN = 1.06;

function framingFov(preset: CameraPreset, aspect: number): number {
  if (!preset.adaptive || aspect >= FRAMING_ASPECT) {
    return preset.fov;
  }

  const halfFov = THREE.MathUtils.degToRad(preset.fov) / 2;
  const widened = Math.atan(Math.tan(halfFov) * (FRAMING_ASPECT / aspect));
  return Math.min(THREE.MathUtils.radToDeg(widened * 2), MAX_ADAPTIVE_FOV);
}

interface CameraTransition {
  fromPosition: THREE.Vector3;
  toPosition: THREE.Vector3;
  fromTarget: THREE.Vector3;
  toTarget: THREE.Vector3;
  fromFov: number;
  toFov: number;
  elapsed: number;
}

function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

export class CameraController {
  private readonly camera: THREE.PerspectiveCamera;
  private readonly controls: OrbitControls;
  private readonly target = new THREE.Vector3();

  private mode: CameraMode = DEFAULT_CAMERA_MODE;
  private transition: CameraTransition | null = null;
  private aspect: number;
  private interactionLocked = false;
  private levelBounds: THREE.Box3 | null = null;

  constructor(
    camera: THREE.PerspectiveCamera,
    domElement: HTMLElement,
    initialMode: CameraMode = DEFAULT_CAMERA_MODE,
    initialAspect = FRAMING_ASPECT,
  ) {
    this.camera = camera;
    this.aspect = initialAspect > 0 ? initialAspect : FRAMING_ASPECT;

    this.controls = new OrbitControls(camera, domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = ORBIT_SETTINGS.dampingFactor;
    this.controls.enablePan = false;
    this.controls.minDistance = ORBIT_SETTINGS.minDistance;
    this.controls.maxDistance = ORBIT_SETTINGS.maxDistance;
    this.controls.minPolarAngle = ORBIT_SETTINGS.minPolarAngle;
    this.controls.maxPolarAngle = ORBIT_SETTINGS.maxPolarAngle;
    this.controls.rotateSpeed = ORBIT_SETTINGS.rotateSpeed;
    this.controls.zoomSpeed = ORBIT_SETTINGS.zoomSpeed;
    this.controls.enabled = false;

    this.applyPreset(initialMode);
  }

  getMode(): CameraMode {
    return this.mode;
  }

  isTransitioning(): boolean {
    return this.transition !== null;
  }

  lockInteraction(locked: boolean): void {
    this.interactionLocked = locked;
    this.controls.enabled = !locked && this.mode === 'orbit' && !this.transition;
  }

  setAspect(aspect: number): void {
    if (!(aspect > 0) || aspect === this.aspect) {
      return;
    }
    this.aspect = aspect;

    const preset = this.presetFor(this.mode);
    if (!preset.adaptive) {
      return;
    }

    const fov = framingFov(preset, this.aspect);
    if (this.transition) {
      this.transition.toFov = fov;
      return;
    }

    this.camera.fov = fov;
    this.camera.updateProjectionMatrix();
  }

  setLevelBounds(bounds: THREE.Box3 | null): void {
    this.levelBounds = bounds ? bounds.clone() : null;
    const orbit = this.presetFor('orbit');
    const distance = new THREE.Vector3(...orbit.position).distanceTo(
      new THREE.Vector3(...orbit.target),
    );
    this.controls.maxDistance = Math.max(ORBIT_SETTINGS.maxDistance, distance * 1.25);
  }

  setMode(mode: CameraMode): void {
    if (mode === this.mode) {
      return;
    }

    const preset = this.presetFor(mode);
    this.mode = mode;
    this.controls.enabled = false;

    this.transition = {
      fromPosition: this.camera.position.clone(),
      toPosition: new THREE.Vector3(...preset.position),
      fromTarget: this.target.clone(),
      toTarget: new THREE.Vector3(...preset.target),
      fromFov: this.camera.fov,
      toFov: framingFov(preset, this.aspect),
      elapsed: 0,
    };
  }

  resetTo(mode: CameraMode): void {
    this.transition = null;
    this.applyPreset(mode);
  }

  update(delta: number): void {
    const transition = this.transition;

    if (transition) {
      transition.elapsed += delta;
      const progress = Math.min(transition.elapsed / TRANSITION_DURATION, 1);
      const eased = easeInOutCubic(progress);

      this.camera.position.lerpVectors(transition.fromPosition, transition.toPosition, eased);
      this.target.lerpVectors(transition.fromTarget, transition.toTarget, eased);
      this.camera.fov = THREE.MathUtils.lerp(transition.fromFov, transition.toFov, eased);
      this.camera.updateProjectionMatrix();
      this.camera.lookAt(this.target);

      if (progress >= 1) {
        this.transition = null;
        if (this.mode === 'orbit' && !this.interactionLocked) {
          this.controls.target.copy(this.target);
          this.controls.enabled = true;
          this.controls.update();
        }
      }
      return;
    }

    if (this.mode === 'orbit') {
      this.controls.update();
    }
  }

  dispose(): void {
    this.transition = null;
    this.controls.dispose();
  }

  private presetFor(mode: CameraMode): CameraPreset {
    const base = CAMERA_PRESETS[mode];
    const bounds = this.levelBounds;
    if (!bounds || bounds.isEmpty() || mode === 'pov') {
      return base;
    }

    if (mode === 'side') {
      const centerX = (bounds.min.x + bounds.max.x) / 2;
      const halfSpanX = (bounds.max.x - bounds.min.x) / 2;
      const halfFov = THREE.MathUtils.degToRad(base.fov) / 2;
      const halfSpanZ = Math.tan(halfFov) * FRAMING_ASPECT;
      const distance = (halfSpanX / halfSpanZ) * BOUNDS_MARGIN;
      return {
        ...base,
        position: [centerX, base.position[1], bounds.max.z + distance],
        target: [centerX, base.target[1], 0],
      };
    }

    const center = bounds.getCenter(new THREE.Vector3());
    const size = bounds.getSize(new THREE.Vector3());
    const radius = size.length() / 2;
    const halfFov = THREE.MathUtils.degToRad(base.fov) / 2;
    const required = (radius / Math.sin(halfFov)) * BOUNDS_MARGIN;

    const target = new THREE.Vector3(center.x, center.y, center.z);
    const offset = new THREE.Vector3(...base.position).sub(new THREE.Vector3(...base.target));
    const scale = Math.max(1, required / offset.length());
    const position = target.clone().add(offset.multiplyScalar(scale));

    return {
      ...base,
      position: [position.x, position.y, position.z],
      target: [target.x, target.y, target.z],
    };
  }

  private applyPreset(mode: CameraMode): void {
    const preset = this.presetFor(mode);

    this.mode = mode;
    this.camera.position.set(...preset.position);
    this.target.set(...preset.target);
    this.camera.fov = framingFov(preset, this.aspect);
    this.camera.updateProjectionMatrix();
    this.camera.lookAt(this.target);

    this.controls.target.copy(this.target);
    this.controls.enabled = mode === 'orbit' && !this.interactionLocked;

    if (this.controls.enabled) {
      this.controls.update();
    }
  }
}
