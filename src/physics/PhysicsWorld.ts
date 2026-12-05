import type { Collider, ColliderHandle, RigidBody } from '@dimforge/rapier3d';
import { PHYSICS_CONFIG, MATERIAL_PRESETS } from './PhysicsConfig';
import { COLLISION_GROUPS } from './CollisionGroups';

type RapierModule = typeof import('@dimforge/rapier3d/exports');

export type { RapierModule };

export interface CollisionEvent {
  colliderA: ColliderHandle;
  colliderB: ColliderHandle;
  started: boolean;
}

export type CollisionListener = (event: CollisionEvent) => void;

let rapierPromise: Promise<RapierModule> | null = null;

/** Loading the module is the WASM initialisation barrier; only do it once. */
export function loadRapier(): Promise<RapierModule> {
  rapierPromise ??= (async () => {
    const module = await import('@dimforge/rapier3d');
    const api = module.default ?? module;
    const maybeInit = (api as { init?: () => Promise<void> }).init;
    if (typeof maybeInit === 'function') {
      await maybeInit();
    }
    return api;
  })();
  return rapierPromise;
}

let activeWorld: PhysicsWorld | null = null;

export class PhysicsWorld {
  readonly rapier: RapierModule;
  readonly world: InstanceType<RapierModule['World']>;
  private readonly eventQueue: InstanceType<RapierModule['EventQueue']>;
  private readonly listeners = new Set<CollisionListener>();
  private readonly recentEvents: CollisionEvent[] = [];
  private steps = 0;

  static async create(): Promise<PhysicsWorld> {
    if (activeWorld) {
      throw new Error('PhysicsWorld is already active; dispose it before creating another.');
    }
    const rapier = await loadRapier();
    const world = new PhysicsWorld(rapier);
    activeWorld = world;
    return world;
  }

  private constructor(rapier: RapierModule) {
    this.rapier = rapier;
    this.world = new rapier.World({ ...PHYSICS_CONFIG.gravity });
    const parameters = this.world.integrationParameters;
    parameters.dt = PHYSICS_CONFIG.fixedTimeStep;
    parameters.numSolverIterations = PHYSICS_CONFIG.solverIterations;
    this.eventQueue = new rapier.EventQueue(true);
  }

  get stepCount(): number {
    return this.steps;
  }

  get bodyCount(): number {
    return this.world.bodies.len();
  }

  get colliderCount(): number {
    return this.world.colliders.len();
  }

  get recent(): readonly CollisionEvent[] {
    return this.recentEvents;
  }

  onCollision(listener: CollisionListener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  step(): void {
    this.world.step(this.eventQueue);
    this.steps += 1;

    const events: CollisionEvent[] = [];
    this.eventQueue.drainCollisionEvents((colliderA, colliderB, started) => {
      events.push({ colliderA, colliderB, started });
    });
    if (events.length === 0) {
      return;
    }

    this.recentEvents.push(...events);
    if (this.recentEvents.length > 64) {
      this.recentEvents.splice(0, this.recentEvents.length - 64);
    }
    for (const listener of this.listeners) {
      for (const event of events) {
        listener(event);
      }
    }
  }

  createGround(topY: number): { body: RigidBody; collider: Collider } {
    const { halfExtents } = PHYSICS_CONFIG.ground;
    const material = MATERIAL_PRESETS.ground;
    const body = this.world.createRigidBody(
      this.rapier.RigidBodyDesc.fixed().setTranslation(0, topY - halfExtents.y, 0),
    );
    const collider = this.world.createCollider(
      this.rapier.ColliderDesc.cuboid(halfExtents.x, halfExtents.y, halfExtents.z)
        .setFriction(material.friction)
        .setRestitution(material.restitution)
        .setCollisionGroups(COLLISION_GROUPS.ground)
        .setActiveEvents(this.rapier.ActiveEvents.COLLISION_EVENTS),
      body,
    );
    return { body, collider };
  }

  dispose(): void {
    this.listeners.clear();
    this.recentEvents.length = 0;
    this.eventQueue.free();
    this.world.free();
    if (activeWorld === this) {
      activeWorld = null;
    }
  }
}
