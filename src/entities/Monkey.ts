import * as THREE from 'three';
import type { Collider, RigidBody, Vector, World } from '@dimforge/rapier3d';
import type { RapierModule } from '../physics/PhysicsWorld';
import { COLLISION_GROUPS } from '../physics/CollisionGroups';

/** Explicit lifecycle of a monkey target. */
export type MonkeyState = 'ACTIVE' | 'HIT' | 'FALLING' | 'DEFEATED';

export interface MonkeySpawn {
  /** Stable target id from level data. */
  id: string;
  /** World-space point where the monkey's feet rest (the platform top). */
  feet: THREE.Vector3;
  /**
   * World-space yaw in radians. The model's front is local +Z, so facing the
   * shooter (world -X) is `-PI / 2`; use `yawToward` to derive it.
   */
  facing: number;
}

/**
 * Yaw that turns the model's local +Z front toward `point` when viewed from
 * `origin` (both world space). Keeps the model upright.
 */
export function yawToward(origin: THREE.Vector3, point: THREE.Vector3): number {
  return Math.atan2(point.x - origin.x, point.z - origin.z);
}

export interface MonkeyOptions {
  radius?: number;
  /** Half-height of the capsule's cylindrical segment. */
  halfHeight?: number;
  density?: number;
  /** Vertical drop below the spawn that registers as "knocked off". */
  fallDrop?: number;
  /** Horizontal displacement from the spawn that registers as "knocked off". */
  knockDistance?: number;
}

const DEFAULT_RADIUS = 0.34;
const DEFAULT_HALF_HEIGHT = 0.42;
const DEFAULT_DENSITY = 130;
const DEFAULT_FALL_DROP = 2.0;
const DEFAULT_KNOCK_DISTANCE = 3.4;
/** Small lift so the capsule starts just above the platform and settles down. */
const SPAWN_GAP = 0.02;
/** Seconds a HIT monkey may spend recovering before returning to ACTIVE. */
const HIT_RECOVERY = 0.7;

const UP = new THREE.Vector3(0, 1, 0);

interface MonkeyModel {
  group: THREE.Group;
  fur: THREE.MeshStandardMaterial;
  face: THREE.MeshStandardMaterial;
}

/** Builds a stylized cartoon monkey around the body centre. */
function createMonkeyModel(standOffset: number): MonkeyModel {
  const group = new THREE.Group();

  const fur = new THREE.MeshStandardMaterial({ color: 0x6f4a2f, roughness: 0.82, flatShading: true });
  const furLight = new THREE.MeshStandardMaterial({ color: 0x7d5636, roughness: 0.8, flatShading: true });
  const face = new THREE.MeshStandardMaterial({ color: 0xe6c39a, roughness: 0.7 });
  const belly = new THREE.MeshStandardMaterial({ color: 0xd9b489, roughness: 0.75 });
  const dark = new THREE.MeshStandardMaterial({ color: 0x241a12, roughness: 0.5 });
  const earInner = new THREE.MeshStandardMaterial({ color: 0xc59c74, roughness: 0.7 });

  const add = (mesh: THREE.Mesh, parent: THREE.Object3D = group): THREE.Mesh => {
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  };

  const sphere = new THREE.SphereGeometry(1, 16, 12);

  // Legs and feet.
  const legGeometry = new THREE.CapsuleGeometry(0.11, 0.34, 4, 8);
  const legY = -standOffset + 0.11 + 0.17;
  for (const x of [-0.15, 0.15]) {
    const leg = add(new THREE.Mesh(legGeometry, fur));
    leg.position.set(x, legY, 0);
    const foot = add(new THREE.Mesh(sphere, dark));
    foot.scale.set(0.13, 0.08, 0.18);
    foot.position.set(x, -standOffset + 0.07, 0.06);
  }

  // Torso.
  const torso = add(new THREE.Mesh(new THREE.CapsuleGeometry(0.27, 0.36, 6, 14), fur));
  torso.position.y = 0.0;
  const bellyPatch = add(new THREE.Mesh(sphere, belly));
  bellyPatch.scale.set(0.2, 0.26, 0.14);
  bellyPatch.position.set(0, 0.02, 0.2);

  // Arms.
  const armGeometry = new THREE.CapsuleGeometry(0.085, 0.32, 4, 8);
  for (const side of [-1, 1]) {
    const arm = add(new THREE.Mesh(armGeometry, furLight));
    arm.position.set(side * 0.3, 0.12, 0.02);
    arm.rotation.z = side * 0.55;
    const hand = add(new THREE.Mesh(sphere, dark));
    hand.scale.setScalar(0.09);
    hand.position.set(side * 0.42, -0.12, 0.05);
  }

  // Head.
  const head = add(new THREE.Mesh(new THREE.SphereGeometry(0.3, 18, 14), fur));
  head.position.y = 0.6;
  const faceMask = add(new THREE.Mesh(sphere, face));
  faceMask.scale.set(0.22, 0.22, 0.16);
  faceMask.position.set(0, 0.58, 0.2);

  // Muzzle and nose.
  const muzzle = add(new THREE.Mesh(sphere, belly));
  muzzle.scale.set(0.13, 0.1, 0.1);
  muzzle.position.set(0, 0.5, 0.33);
  const nose = add(new THREE.Mesh(sphere, dark));
  nose.scale.setScalar(0.035);
  nose.position.set(0, 0.54, 0.4);

  // Eyes with tiny highlights.
  for (const side of [-1, 1]) {
    const eye = add(new THREE.Mesh(sphere, dark));
    eye.scale.setScalar(0.05);
    eye.position.set(side * 0.1, 0.64, 0.32);
    const glint = add(new THREE.Mesh(sphere, new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.3 })));
    glint.scale.setScalar(0.016);
    glint.position.set(side * 0.085, 0.665, 0.36);
  }

  // Ears.
  for (const side of [-1, 1]) {
    const ear = add(new THREE.Mesh(sphere, fur));
    ear.scale.set(0.11, 0.13, 0.06);
    ear.position.set(side * 0.3, 0.66, 0);
    const inner = add(new THREE.Mesh(sphere, earInner));
    inner.scale.set(0.06, 0.08, 0.03);
    inner.position.set(side * 0.31, 0.66, 0.03);
  }

  // Hair tuft.
  const tuft = add(new THREE.Mesh(new THREE.ConeGeometry(0.05, 0.14, 6), furLight));
  tuft.position.set(0, 0.92, 0);

  // Curled tail behind the body.
  const tailCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0, -0.1, -0.18),
    new THREE.Vector3(0, -0.28, -0.42),
    new THREE.Vector3(0.05, -0.5, -0.5),
    new THREE.Vector3(0.1, -0.66, -0.34),
    new THREE.Vector3(0.06, -0.7, -0.14),
  ]);
  const tail = add(new THREE.Mesh(new THREE.TubeGeometry(tailCurve, 18, 0.045, 6, false), fur));
  tail.castShadow = true;

  group.name = 'monkey';
  return { group, fur, face };
}

/**
 * A dynamic monkey target. Rapier owns its motion; the entity polls its body
 * after each fixed step to detect being knocked off its platform. A monkey is
 * defeated exactly once, when it either falls below its spawn or is displaced
 * far enough sideways, so a light touch never counts as an elimination.
 */
export class Monkey {
  readonly id: string;
  readonly object: THREE.Group;
  readonly body: RigidBody;
  readonly collider: Collider;
  /** World-space body centre at spawn, used as the displacement reference. */
  readonly spawnCenter: THREE.Vector3;
  /** World Y below which the monkey counts as fallen off. */
  readonly defeatY: number;

  private stateValue: MonkeyState = 'ACTIVE';
  private hitTimer = 0;
  private readonly fallDrop: number;
  private readonly knockDistance: number;
  private readonly fur: THREE.MeshStandardMaterial;
  private readonly face: THREE.MeshStandardMaterial;
  private readonly positionOut: Vector = { x: 0, y: 0, z: 0 };
  private readonly velocityOut: Vector = { x: 0, y: 0, z: 0 };

  constructor(rapier: RapierModule, world: World, spawn: MonkeySpawn, options: MonkeyOptions = {}) {
    this.id = spawn.id;
    const radius = options.radius ?? DEFAULT_RADIUS;
    const halfHeight = options.halfHeight ?? DEFAULT_HALF_HEIGHT;
    const density = options.density ?? DEFAULT_DENSITY;
    this.fallDrop = options.fallDrop ?? DEFAULT_FALL_DROP;
    this.knockDistance = options.knockDistance ?? DEFAULT_KNOCK_DISTANCE;

    const standOffset = halfHeight + radius;
    const centerY = spawn.feet.y + standOffset + SPAWN_GAP;
    const facing = spawn.facing;

    const model = createMonkeyModel(standOffset);
    this.fur = model.fur;
    this.face = model.face;
    this.object = model.group;
    this.object.position.set(spawn.feet.x, centerY, spawn.feet.z);
    this.object.rotation.y = facing;
    this.object.updateMatrix();
    this.object.updateMatrixWorld(true);

    const yaw = new THREE.Quaternion().setFromAxisAngle(UP, facing);
    const bodyDescription = rapier.RigidBodyDesc.dynamic()
      .setTranslation(spawn.feet.x, centerY, spawn.feet.z)
      .setRotation({ x: yaw.x, y: yaw.y, z: yaw.z, w: yaw.w })
      .setLinearDamping(0.1)
      .setAngularDamping(0.4)
      .setCanSleep(true);
    this.body = world.createRigidBody(bodyDescription);

    this.collider = world.createCollider(
      rapier.ColliderDesc.capsule(halfHeight, radius)
        .setDensity(density)
        .setFriction(0.7)
        .setRestitution(0.06)
        .setCollisionGroups(COLLISION_GROUPS.monkey)
        .setActiveEvents(rapier.ActiveEvents.COLLISION_EVENTS),
      this.body,
    );

    this.spawnCenter = new THREE.Vector3(spawn.feet.x, centerY, spawn.feet.z);
    this.defeatY = centerY - this.fallDrop;
  }

  get state(): MonkeyState {
    return this.stateValue;
  }

  get isDefeated(): boolean {
    return this.stateValue === 'DEFEATED';
  }

  /** Marks contact with a projectile or a strong structure hit for feedback. */
  markHit(): void {
    if (this.stateValue === 'DEFEATED') {
      return;
    }
    if (this.stateValue === 'ACTIVE') {
      this.stateValue = 'HIT';
      this.object.scale.set(1.08, 0.94, 1.08);
    }
    this.hitTimer = HIT_RECOVERY;
  }

  /**
   * Polls the Rapier body after a fixed step and returns true the single time
   * the monkey transitions to DEFEATED.
   */
  update(dt: number): boolean {
    if (this.stateValue === 'DEFEATED') {
      return false;
    }

    this.body.translation(this.positionOut);
    this.body.linvel(this.velocityOut);
    const t = this.positionOut;
    const v = this.velocityOut;
    const dy = t.y - this.spawnCenter.y;
    const horizontal = Math.hypot(t.x - this.spawnCenter.x, t.z - this.spawnCenter.z);
    const speed = Math.hypot(v.x, v.y, v.z);

    if (this.stateValue === 'HIT') {
      this.hitTimer -= dt;
      if (this.hitTimer <= 0 && speed < 0.7 && dy > -0.4) {
        this.stateValue = 'ACTIVE';
        this.object.scale.set(1, 1, 1);
      }
    }

    if (this.stateValue !== 'FALLING' && dy < -0.45 && v.y < -0.2) {
      this.stateValue = 'FALLING';
    }

    const fell = t.y < this.defeatY;
    const knockedOff = horizontal > this.knockDistance;
    if (fell || knockedOff) {
      this.stateValue = 'DEFEATED';
      this.applyDefeatedVisual();
      return true;
    }
    return false;
  }

  // Teardown is owned by GameApp.teardownLevel(): it removes every level body
  // and disposes the level group the monkey visual is re-parented under. A
  // per-monkey dispose() would free the same body/subtree twice.

  private applyDefeatedVisual(): void {
    this.object.scale.set(1, 1, 1);
    this.fur.color.setHex(0x6f7076);
    this.fur.emissive.setHex(0x000000);
    this.face.color.setHex(0x9d9d9d);
    this.face.emissive.setHex(0x2a0000);
  }
}
