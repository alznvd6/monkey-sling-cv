import * as THREE from 'three';
import type { World } from '@dimforge/rapier3d';
import type { RapierModule } from '../physics/PhysicsWorld';
import type { PhysicsEntity, PhysicsSync } from '../physics/PhysicsSync';
import { DynamicProjectile } from '../entities/Projectile';
import type { SlingshotModel } from '../entities/createSlingshot';
import type { CameraController } from '../camera/CameraController';
import type { HUD } from '../ui/HUD';
import { LevelState } from './LevelState';
import type { TrajectoryPreview } from './TrajectoryPreview';
import { SLINGSHOT_TUNING } from './SlingshotConfig';
import { mapGestureToAim } from '../input/gestureMapping';
import type { GestureAim } from '../input/gestureMapping';

export interface SlingshotControllerOptions {
  camera: THREE.PerspectiveCamera;
  domElement: HTMLElement;
  scene: THREE.Scene;
  slingshot: SlingshotModel;
  /** High-level group used for the loaded coconut visual. */
  loadedVisual: THREE.Object3D;
  rapier: RapierModule;
  world: World;
  sync: PhysicsSync;
  preview: TrajectoryPreview;
  levelState: LevelState;
  hud: HUD;
  cameraController: CameraController;
  projectileRadius: number;
  /** Notifies the session after a shot is spent (drives level status). */
  onShotFired?: () => void;
}

interface LaunchedShot {
  projectile: DynamicProjectile;
  entity: PhysicsEntity;
  age: number;
}

/**
 * Turns pointer input into a physically constrained slingshot draw, and launches
 * real Rapier projectiles. All four camera modes are supported: side, isometric
 * and stable orbit use a world-plane raycast; POV (and a near-parallel orbit)
 * fall back to a virtual mapping that synthesises the pull from screen delta.
 */
export class SlingshotController {
  private readonly camera: THREE.PerspectiveCamera;
  private readonly domElement: HTMLElement;
  private readonly slingshot: SlingshotModel;
  private readonly loadedVisual: THREE.Object3D;
  private readonly rapier: RapierModule;
  private readonly world: World;
  private readonly sync: PhysicsSync;
  private readonly preview: TrajectoryPreview;
  private readonly levelState: LevelState;
  private readonly hud: HUD;
  private readonly cameraController: CameraController;
  private readonly projectileRadius: number;
  private readonly onShotFired: (() => void) | undefined;

  private readonly restWorld = new THREE.Vector3();
  private readonly projectileWorld = new THREE.Vector3();
  private readonly offset = new THREE.Vector3();
  private readonly dragOriginWorld = new THREE.Vector3();
  private readonly projectileOffsetLocal = new THREE.Vector3();
  private readonly pouchLocal = new THREE.Vector3();
  private readonly localPos = new THREE.Vector3();
  private readonly plane = new THREE.Plane();
  private readonly raycaster = new THREE.Raycaster();
  private readonly ndc = new THREE.Vector2();
  private readonly planePoint = new THREE.Vector3();
  private readonly temp = new THREE.Vector3();
  private readonly pull = new THREE.Vector3();
  private readonly velocity = new THREE.Vector3();

  private readonly launched: LaunchedShot[] = [];

  private pointerId: number | null = null;
  private aiming = false;
  private externalInputEnabled = false;
  private gestureAiming = false;
  private gestureAim: GestureAim | null = null;
  private gesturePower = 0;
  private gestureDrawDistance = 0;
  private useVirtual = false;
  private haveMovement = false;
  private pressX = 0;
  private pressY = 0;
  private reloadTimer = 0;
  private drawRatioValue = 0;
  private disposed = false;

  constructor(options: SlingshotControllerOptions) {
    this.camera = options.camera;
    this.domElement = options.domElement;
    this.slingshot = options.slingshot;
    this.loadedVisual = options.loadedVisual;
    this.rapier = options.rapier;
    this.world = options.world;
    this.sync = options.sync;
    this.preview = options.preview;
    this.levelState = options.levelState;
    this.hud = options.hud;
    this.cameraController = options.cameraController;
    this.projectileRadius = options.projectileRadius;
    this.onShotFired = options.onShotFired;

    this.projectileOffsetLocal.copy(options.slingshot.projectileOffset);
    options.slingshot.group.updateWorldMatrix(true, false);
    this.restWorld.copy(options.slingshot.launchAnchor);
    options.slingshot.group.localToWorld(this.restWorld);
    this.projectileWorld.copy(this.restWorld);
    this.plane.set(new THREE.Vector3(0, 0, 1), -this.restWorld.z);

    options.scene.add(options.preview.object);
    this.syncPouch();
    this.hud.setShots(0, this.levelState.maxShots);

    this.domElement.addEventListener('pointerdown', this.handlePointerDown, true);
    this.domElement.addEventListener('pointermove', this.handlePointerMove);
    this.domElement.addEventListener('pointerup', this.handlePointerUp);
    this.domElement.addEventListener('pointercancel', this.handlePointerCancel);
    window.addEventListener('blur', this.handleWindowBlur);
    document.addEventListener('visibilitychange', this.handleVisibilityChange);
  }

  get isAiming(): boolean {
    return this.aiming;
  }

  get drawRatio(): number {
    return this.drawRatioValue;
  }

  get isGestureAiming(): boolean {
    return this.gestureAiming;
  }

  /**
   * Selects computer-vision or pointer ownership. Switching either way aborts
   * any draw in progress without spending ammo.
   */
  setExternalInputEnabled(enabled: boolean): void {
    if (this.externalInputEnabled === enabled) {
      return;
    }
    this.externalInputEnabled = enabled;
    if (enabled) {
      if (this.aiming) {
        this.endAim(false);
      }
    } else {
      this.cancelGestureAim();
    }
  }

  /** Starts a draw from validated gesture state. Returns false if refused. */
  beginGestureAim(): boolean {
    if (
      !this.externalInputEnabled ||
      this.aiming ||
      !this.levelState.canAim ||
      this.cameraController.isTransitioning()
    ) {
      return false;
    }
    this.aiming = true;
    this.gestureAiming = true;
    this.gestureAim = null;
    this.gesturePower = 0;
    this.gestureDrawDistance = 0;
    this.pointerId = null;
    this.haveMovement = true;
    this.drawRatioValue = 0;
    this.offset.set(0, 0, 0);
    this.projectileWorld.copy(this.restWorld);
    this.syncPouch();

    this.levelState.setState('aiming');
    this.cameraController.lockInteraction(true);
    this.loadedVisual.scale.setScalar(1.08);
    this.dragOriginWorld.copy(this.restWorld);
    this.useVirtual = false;
    return true;
  }

  /** Applies normalized CV power/pitch/yaw as an exact 3D launch. */
  updateGestureDraw(power: number, steeringX: number, steeringY: number): void {
    if (!this.externalInputEnabled || !this.gestureAiming || !this.aiming) {
      return;
    }
    const aim = mapGestureToAim(power, steeringX, steeringY);
    this.gestureAim = aim;
    this.gesturePower = aim.power;
    this.gestureDrawDistance = aim.offset.back;

    this.offset.set(aim.offset.x, aim.offset.y, aim.offset.z);
    this.projectileWorld.copy(this.restWorld).add(this.offset);
    this.syncPouch();

    this.haveMovement = aim.power > 0;
    this.drawRatioValue = aim.power;
    if (aim.power > 0.01) {
      this.preview.update(this.projectileWorld, this.temp.copy(aim.velocity));
      this.hud.setPower(
        Math.pow(this.drawRatioValue, SLINGSHOT_TUNING.powerExponent),
      );
    } else {
      this.preview.clear();
      this.hud.setPower(null);
    }
  }

  /** Releases through the normal fire path (ammo, reload, score, physics). */
  releaseGestureAim(): void {
    if (!this.externalInputEnabled || !this.gestureAiming || !this.aiming) {
      return;
    }
    this.haveMovement = true;
    // endAim() keeps gesture ownership until after computeVelocity(), so the
    // explicit 3-axis launch vector (not the visual offset) is what fires.
    this.endAim(true);
  }

  /** Cancels a CV draw; never launches and never consumes ammo. */
  cancelGestureAim(): void {
    if (this.aiming && this.gestureAiming) {
      this.endAim(false);
    }
    this.clearGestureState();
  }

  /** Dev-only snapshot for the debug harness. */
  get debugInfo(): Record<string, unknown> {
    return {
      state: this.levelState.state,
      status: this.levelState.status,
      aiming: this.aiming,
      drawRatio: this.drawRatioValue,
      shotsUsed: this.levelState.shotsUsed,
      remaining: this.levelState.remaining,
      launched: this.launched.length,
      activeProjectiles: this.activeProjectileCount,
      useVirtual: this.useVirtual,
      externalInput: this.externalInputEnabled,
      gestureAiming: this.gestureAiming,
      gesturePower: this.gesturePower,
      gestureDrawDistance: this.gestureDrawDistance,
      gesturePitchDeg: this.gestureAim?.pitchDeg ?? 0,
      gestureYawDeg: this.gestureAim?.yawDeg ?? 0,
      gestureSpeed: this.gestureAim?.speed ?? 0,
    };
  }

  /** Number of launched coconuts still in the physics world. */
  get launchedCount(): number {
    return this.launched.length;
  }

  /** Launched coconuts that are still moving fast enough to affect gameplay. */
  get activeProjectileCount(): number {
    let count = 0;
    for (const shot of this.launched) {
      if (this.projectileIsActive(shot)) {
        count += 1;
      }
    }
    return count;
  }

  hasActiveProjectiles(): boolean {
    return this.activeProjectileCount > 0;
  }

  /** Advances reload timing and culls projectiles that have fallen away. */
  update(delta: number): void {
    if (this.disposed) {
      return;
    }
    this.updateProjectiles(delta);

    if (this.levelState.state !== 'reloading') {
      return;
    }
    this.reloadTimer -= delta;
    if (this.reloadTimer > 0) {
      return;
    }
    if (this.levelState.hasAmmo) {
      this.loadedVisual.visible = true;
      this.offset.set(0, 0, 0);
      this.projectileWorld.copy(this.restWorld);
      this.syncPouch();
      this.levelState.setState('ready');
    } else {
      this.levelState.setState('out-of-ammo');
    }
  }

  /** Aborts any in-progress draw (used on camera switches, blur, resize). */
  cancelAim(): void {
    if (this.aiming) {
      this.endAim(false);
    }
    this.clearGestureState();
  }

  /** Clears every launched projectile and returns the slingshot to rest. */
  reset(): void {
    this.cancelAim();
    this.clearLaunched();

    this.levelState.reset();
    this.levelState.setStatus('loading');
    this.reloadTimer = 0;
    this.offset.set(0, 0, 0);
    this.projectileWorld.copy(this.restWorld);
    this.loadedVisual.visible = true;
    this.syncPouch();
    this.preview.clear();
    this.hud.setPower(null);
    this.hud.setShots(0, this.levelState.maxShots);
  }

  dispose(): void {
    if (this.disposed) {
      return;
    }
    this.disposed = true;

    this.domElement.removeEventListener('pointerdown', this.handlePointerDown, true);
    this.domElement.removeEventListener('pointermove', this.handlePointerMove);
    this.domElement.removeEventListener('pointerup', this.handlePointerUp);
    this.domElement.removeEventListener('pointercancel', this.handlePointerCancel);
    window.removeEventListener('blur', this.handleWindowBlur);
    document.removeEventListener('visibilitychange', this.handleVisibilityChange);

    this.aiming = false;
    this.clearGestureState();
    this.externalInputEnabled = false;
    this.pointerId = null;
    this.cameraController.lockInteraction(false);
    this.loadedVisual.scale.setScalar(1);
    this.hud.setPower(null);

    this.clearLaunched();
    this.preview.dispose();
  }

  private updateProjectiles(delta: number): void {
    for (let i = this.launched.length - 1; i >= 0; i -= 1) {
      const shot = this.launched[i];
      shot.age += delta;
      const t = shot.projectile.body.translation();
      if (t.y < -12 || shot.age > 20) {
        shot.projectile.dispose(this.world);
        this.sync.unregister(shot.entity);
        this.launched.splice(i, 1);
      }
    }
  }

  private projectileIsActive(shot: LaunchedShot): boolean {
    const body = shot.projectile.body;
    if (body.isSleeping()) {
      return false;
    }
    const v = body.linvel();
    const w = body.angvel();
    const linear = Math.hypot(v.x, v.y, v.z);
    const angular = Math.hypot(w.x, w.y, w.z);
    return linear > 0.35 || angular > 0.9;
  }

  private clearLaunched(): void {
    for (const shot of this.launched) {
      shot.projectile.dispose(this.world);
      this.sync.unregister(shot.entity);
    }
    this.launched.length = 0;
  }

  private handlePointerDown = (event: PointerEvent): void => {
    if (this.disposed || this.externalInputEnabled || !event.isPrimary) {
      return;
    }
    if (event.pointerType === 'mouse' && event.button !== 0) {
      return;
    }
    if (!this.levelState.canAim || this.cameraController.isTransitioning()) {
      return;
    }

    this.setRayFromPointer(event);
    if (!this.hitTest(this.projectileWorld)) {
      return;
    }
    this.beginAim(event);
    event.preventDefault();
  };

  private handlePointerMove = (event: PointerEvent): void => {
    if (!this.aiming || event.pointerId !== this.pointerId) {
      return;
    }
    if (!this.haveMovement) {
      const dx = event.clientX - this.pressX;
      const dy = event.clientY - this.pressY;
      if (Math.hypot(dx, dy) < SLINGSHOT_TUNING.pressJitterPixels) {
        return;
      }
      this.haveMovement = true;
    }
    this.setRayFromPointer(event);
    this.updateOffsetFromPointer(event);
    event.preventDefault();
  };

  private handlePointerUp = (event: PointerEvent): void => {
    if (!this.aiming || event.pointerId !== this.pointerId) {
      return;
    }
    this.endAim(true);
  };

  private handlePointerCancel = (event: PointerEvent): void => {
    if (!this.aiming || event.pointerId !== this.pointerId) {
      return;
    }
    this.endAim(false);
  };

  private handleWindowBlur = (): void => {
    this.cancelAim();
  };

  private handleVisibilityChange = (): void => {
    if (document.hidden) {
      this.cancelAim();
    }
  };

  private beginAim(event: PointerEvent): void {
    this.aiming = true;
    this.clearGestureState();
    this.pointerId = event.pointerId;
    this.pressX = event.clientX;
    this.pressY = event.clientY;
    this.haveMovement = false;
    this.drawRatioValue = 0;
    this.offset.set(0, 0, 0);

    this.levelState.setState('aiming');
    this.cameraController.lockInteraction(true);
    try {
      this.domElement.setPointerCapture(event.pointerId);
    } catch {
      // Pointer capture is best-effort; the drag still works without it.
    }
    this.loadedVisual.scale.setScalar(1.08);

    const mode = this.cameraController.getMode();
    const planeStable =
      Math.abs(this.raycaster.ray.direction.z) >= SLINGSHOT_TUNING.planeStability;
    this.useVirtual = mode === 'pov' || (mode === 'orbit' && !planeStable);

    if (this.useVirtual) {
      this.dragOriginWorld.copy(this.restWorld);
    } else {
      const point = this.raycaster.ray.intersectPlane(this.plane, this.dragOriginWorld);
      if (!point) {
        this.useVirtual = true;
        this.dragOriginWorld.copy(this.restWorld);
      }
    }
  }

  private endAim(fire: boolean): void {
    if (!this.aiming) {
      this.clearGestureState();
      return;
    }
    const wasGesture = this.gestureAiming;
    this.aiming = false;
    if (this.pointerId !== null) {
      try {
        this.domElement.releasePointerCapture(this.pointerId);
      } catch {
        // Already released by the browser.
      }
      this.pointerId = null;
    }
    this.cameraController.lockInteraction(false);
    this.loadedVisual.scale.setScalar(1);

    // Gesture power owns the intended draw length even if the visual pouch was
    // projected along a steep 3D aim; the physical cone is not used for CV.
    const draw = wasGesture ? this.gestureDrawDistance : this.offset.length();
    const playable =
      this.levelState.status === 'ready' || this.levelState.status === 'playing';
    const mayFire =
      fire &&
      this.haveMovement &&
      playable &&
      this.levelState.state === 'aiming' &&
      this.levelState.hasAmmo &&
      draw >= SLINGSHOT_TUNING.minDraw;

    if (mayFire) {
      this.fire();
    } else {
      this.returnToRest();
    }
    if (wasGesture) {
      this.clearGestureState();
    }
  }

  private fire(): void {
    this.computeVelocity();
    const spawn = { x: this.projectileWorld.x, y: this.projectileWorld.y, z: this.projectileWorld.z };
    const velocity = { x: this.velocity.x, y: this.velocity.y, z: this.velocity.z };

    if (!this.levelState.consumeShot()) {
      this.returnToRest();
      return;
    }

    const projectile = new DynamicProjectile(this.rapier, this.world, {
      position: spawn,
      velocity,
    });
    const entity = this.sync.register({
      label: 'projectile',
      body: projectile.body,
      collider: projectile.collider,
      object: projectile.object,
      dynamic: true,
      attachObject: true,
    });
    this.sync.sync();
    this.launched.push({ projectile, entity, age: 0 });

    this.levelState.setState('launched');
    this.hud.setShots(this.levelState.shotsUsed, this.levelState.maxShots);

    this.loadedVisual.visible = false;
    this.offset.set(0, 0, 0);
    this.drawRatioValue = 0;
    this.projectileWorld.copy(this.restWorld);
    this.syncPouch();
    this.preview.clear();
    this.hud.setPower(null);

    this.levelState.setState('reloading');
    this.reloadTimer = SLINGSHOT_TUNING.reloadDelay;
    this.onShotFired?.();
  }

  private returnToRest(): void {
    this.offset.set(0, 0, 0);
    this.drawRatioValue = 0;
    this.projectileWorld.copy(this.restWorld);
    this.syncPouch();
    this.preview.clear();
    this.hud.setPower(null);
    if (this.levelState.state === 'aiming') {
      this.levelState.setState('ready');
    }
  }

  private updateOffsetFromPointer(event: PointerEvent): void {
    if (this.useVirtual) {
      const t = SLINGSHOT_TUNING;
      const dx = event.clientX - this.pressX;
      const dy = event.clientY - this.pressY;
      const back = THREE.MathUtils.clamp((dy / t.povDrawPixels) * t.maxDraw, 0, t.maxDraw);
      const lateral = THREE.MathUtils.clamp(
        (dx / t.povLateralPixels) * t.maxLateral,
        -t.maxLateral,
        t.maxLateral,
      );
      this.offset.set(-back, -back * t.povPitchTan, lateral);
    } else {
      const point = this.raycaster.ray.intersectPlane(this.plane, this.planePoint);
      if (!point) {
        return;
      }
      this.offset.copy(point).sub(this.dragOriginWorld);
    }
    this.updateFromOffset();
  }

  private updateFromOffset(): void {
    this.constrainOffset();
    this.projectileWorld.copy(this.restWorld).add(this.offset);
    this.syncPouch();

    const draw = this.offset.length();
    this.drawRatioValue = Math.min(1, draw / SLINGSHOT_TUNING.maxDraw);

    const drawing = draw > 0.02 && this.offset.x < -1e-4;
    if (drawing) {
      this.computeVelocity();
      this.preview.update(this.projectileWorld, this.velocity);
      this.hud.setPower(Math.pow(this.drawRatioValue, SLINGSHOT_TUNING.powerExponent));
    } else {
      this.preview.clear();
      this.hud.setPower(null);
    }
  }

  /** Clamps the raw offset to the physical draw volume and firing cone. */
  private constrainOffset(): void {
    const t = SLINGSHOT_TUNING;
    let back = -this.offset.x;
    if (back < 0) {
      back = 0;
    }
    back = Math.min(back, t.maxDraw);

    let vy = THREE.MathUtils.clamp(this.offset.y, -t.maxVerticalDown, t.maxVerticalUp);
    let vz = THREE.MathUtils.clamp(this.offset.z, -t.maxLateral, t.maxLateral);

    const maxPitch = Math.tan(THREE.MathUtils.degToRad(t.maxPitchDeg));
    const maxYaw = Math.tan(THREE.MathUtils.degToRad(t.maxYawDeg));
    const maxV = back * maxPitch;
    const maxZ = back * maxYaw;
    vy = THREE.MathUtils.clamp(vy, -maxV, maxV);
    vz = THREE.MathUtils.clamp(vz, -maxZ, maxZ);

    this.offset.set(-back, vy, vz);

    const length = this.offset.length();
    if (length > t.maxDraw) {
      this.offset.multiplyScalar(t.maxDraw / length);
    }
  }

  private computeVelocity(): void {
    if (this.gestureAiming && this.gestureAim !== null) {
      this.velocity.set(
        this.gestureAim.velocity.x,
        this.gestureAim.velocity.y,
        this.gestureAim.velocity.z,
      );
      return;
    }
    const t = SLINGSHOT_TUNING;
    this.pull.copy(this.offset).multiplyScalar(-1);
    const length = this.pull.length();
    if (length < 1e-6) {
      this.velocity.set(0, 0, 0);
      return;
    }
    const speed =
      t.minSpeed + Math.pow(this.drawRatioValue, t.powerExponent) * (t.maxSpeed - t.minSpeed);
    this.velocity.copy(this.pull).multiplyScalar(speed / length);
  }

  private clearGestureState(): void {
    this.gestureAiming = false;
    this.gestureAim = null;
    this.gesturePower = 0;
    this.gestureDrawDistance = 0;
  }

  private syncPouch(): void {
    this.pouchLocal.copy(this.projectileWorld);
    this.slingshot.group.worldToLocal(this.pouchLocal);
    this.pouchLocal.sub(this.projectileOffsetLocal);
    this.slingshot.setPouch(this.pouchLocal);

    const parent = this.loadedVisual.parent;
    if (parent) {
      this.localPos.copy(this.projectileWorld);
      parent.worldToLocal(this.localPos);
      this.loadedVisual.position.copy(this.localPos);
    } else {
      this.loadedVisual.position.copy(this.projectileWorld);
    }
  }

  private setRayFromPointer(event: PointerEvent): void {
    const rect = this.domElement.getBoundingClientRect();
    this.ndc.set(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      -((event.clientY - rect.top) / rect.height) * 2 + 1,
    );
    this.raycaster.setFromCamera(this.ndc, this.camera);
  }

  /** Ray vs. a forgiving sphere around the loaded coconut. */
  private hitTest(center: THREE.Vector3): boolean {
    const ray = this.raycaster.ray;
    const forward = this.temp.copy(center).sub(ray.origin).dot(ray.direction);
    if (forward <= 0) {
      return false;
    }
    const radius = this.projectileRadius + SLINGSHOT_TUNING.hitPadding;
    return ray.distanceSqToPoint(center) <= radius * radius;
  }
}
