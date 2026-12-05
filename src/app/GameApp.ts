import * as THREE from 'three';
import type { RigidBody } from '@dimforge/rapier3d';
import { Renderer } from '../core/Renderer';
import { GameLoop } from '../core/GameLoop';
import { CameraController } from '../camera/CameraController';
import { CAMERA_PRESETS, DEFAULT_CAMERA_MODE } from '../camera/cameraPresets';
import { createEnvironment, GROUND_Y } from '../world/createEnvironment';
import type { Environment } from '../world/createEnvironment';
import { createLevel } from '../world/createLevel';
import type { Level, LevelConfig } from '../world/createLevel';
import { LEVELS } from '../world/levels';
import { HUD } from '../ui/HUD';
import { CameraSelector } from '../ui/CameraSelector';
import { InputModePanel } from '../ui/InputModePanel';
import { ResultOverlay } from '../ui/ResultOverlay';
import { GestureInputClient } from '../input/GestureInputClient';
import { GestureInputAdapter } from '../input/GestureInputAdapter';
import { InputModeManager } from '../input/InputModeManager';
import type { InputMode } from '../input/InputModeManager';
import { PhysicsWorld } from '../physics/PhysicsWorld';
import { PhysicsSync } from '../physics/PhysicsSync';
import type { PhysicsEntity } from '../physics/PhysicsSync';
import { PhysicsTestLauncher } from '../physics/PhysicsDebug';
import { PHYSICS_CONFIG } from '../physics/PhysicsConfig';
import { DynamicProjectile } from '../entities/Projectile';
import { createBlockBody } from '../entities/DestructibleBlock';
import { Monkey, yawToward } from '../entities/Monkey';
import { LevelState } from '../gameplay/LevelState';
import { TrajectoryPreview } from '../gameplay/TrajectoryPreview';
import { SlingshotController } from '../gameplay/SlingshotController';
import { TargetManager } from '../gameplay/TargetManager';
import { ScoreKeeper } from '../gameplay/Scoring';
import { GameSession } from '../gameplay/GameSession';
import type { LevelResult } from '../gameplay/GameSession';

interface TestShot {
  projectile: DynamicProjectile;
  entity: PhysicsEntity;
}

interface CollisionRecord {
  a: string;
  b: string;
  started: boolean;
}

/** Owns the application lifecycle and coordinates the game systems. */
export class GameApp {
  private readonly root: HTMLElement;

  private renderer: Renderer | null = null;
  private scene: THREE.Scene | null = null;
  private camera: THREE.PerspectiveCamera | null = null;
  private cameraController: CameraController | null = null;
  private loop: GameLoop | null = null;
  private environment: Environment | null = null;
  private hud: HUD | null = null;
  private cameraSelector: CameraSelector | null = null;
  private overlay: ResultOverlay | null = null;
  private inputModeManager: InputModeManager | null = null;
  private gestureClient: GestureInputClient | null = null;
  private gestureAdapter: GestureInputAdapter | null = null;
  private inputModePanel: InputModePanel | null = null;
  private unsubscribeInputMode: (() => void) | null = null;
  private physics: PhysicsWorld | null = null;
  private sync: PhysicsSync | null = null;
  private launcher: PhysicsTestLauncher | null = null;
  private unsubscribeCollisions: (() => void) | null = null;

  // Per-level state. Rebuilt on every load; torn down before a new build.
  private level: Level | null = null;
  private levelState: LevelState | null = null;
  private slingshot: SlingshotController | null = null;
  private targets: TargetManager | null = null;
  private scorer: ScoreKeeper | null = null;
  private session: GameSession | null = null;
  private currentLevelIndex = 0;
  private loading = false;

  private readonly levelBodies: RigidBody[] = [];
  private readonly levelEntities: PhysicsEntity[] = [];
  private readonly monkeyColliders = new Map<number, Monkey>();
  private readonly bestScores = new Map<string, number>();

  private readonly testShots: TestShot[] = [];
  private readonly collisionLog: CollisionRecord[] = [];
  private launchPoint: THREE.Vector3 | null = null;
  private started = false;

  constructor() {
    const root = document.querySelector<HTMLElement>('#app');
    if (!root) {
      throw new Error('Application root "#app" was not found.');
    }
    this.root = root;
  }

  async start(): Promise<void> {
    if (this.started) {
      return;
    }
    this.started = true;

    const shell = document.createElement('div');
    shell.className = 'game-shell';

    const viewport = document.createElement('div');
    viewport.className = 'game-viewport';

    const ui = document.createElement('div');
    ui.className = 'game-ui';

    shell.append(viewport, ui);
    this.root.replaceChildren(shell);

    const scene = new THREE.Scene();
    scene.fog = new THREE.Fog(0xb8e9f7, 85, 260);

    const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 700);
    const renderer = new Renderer(viewport);
    camera.aspect = renderer.aspect;
    camera.updateProjectionMatrix();

    const environment = createEnvironment();
    scene.add(environment.group);

    const cameraController = new CameraController(
      camera,
      renderer.domElement,
      DEFAULT_CAMERA_MODE,
      renderer.aspect,
    );

    renderer.setResizeHandler((width, height) => {
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      cameraController.setAspect(width / height);
    });

    const initial = LEVELS[0];
    const hud = new HUD(ui, {
      level: initial.name,
      shots: 0,
      maxShots: initial.maxShots,
      score: 0,
      targetsDefeated: 0,
      targetsTotal: initial.monkeys.length,
    });

    const cameraSelector = new CameraSelector(
      ui,
      (mode) => {
        // Never leave a draw hanging across a camera change.
        this.slingshot?.cancelAim();
        this.gestureAdapter?.cancelActive();
        this.gestureClient?.sendReset();
        cameraController.setMode(mode);
      },
      DEFAULT_CAMERA_MODE,
    );

    const overlay = new ResultOverlay(ui, {
      onNext: () => this.goToNextLevel(),
      onReplay: () => this.restartLevel(),
    });

    const inputModeManager = new InputModeManager('pointer');
    const inputModePanel = new InputModePanel(ui, {
      onModeChange: (mode) => this.inputModeManager?.setMode(mode),
      onRecalibrate: () => {
        this.gestureAdapter?.cancelActive();
        this.gestureClient?.sendReset();
      },
      onCalibrate: () => {
        if (this.inputModeManager?.mode !== 'gesture') {
          return;
        }
        this.gestureAdapter?.cancelActive();
        this.gestureClient?.sendCalibrate();
      },
      debug: new URLSearchParams(window.location.search).has('cvDebug'),
    });
    const gestureAdapter = new GestureInputAdapter({
      target: {
        beginGestureAim: () => this.slingshot?.beginGestureAim() ?? false,
        updateGestureDraw: (power, steeringX, steeringY) =>
          this.slingshot?.updateGestureDraw(power, steeringX, steeringY),
        releaseGestureAim: () => this.slingshot?.releaseGestureAim(),
        cancelGestureAim: () => this.slingshot?.cancelGestureAim(),
      },
      onTelemetry: (telemetry) => this.inputModePanel?.setTelemetry(telemetry),
    });
    const gestureClient = new GestureInputClient({
      onStatus: (status) => {
        this.inputModePanel?.setConnection(status);
        if (status !== 'connected') {
          this.gestureAdapter?.cancelActive();
        }
      },
      onMessage: (message) => {
        this.inputModePanel?.handleServerMessage(message);
        if (message.type === 'hello') {
          this.inputModePanel?.setHello(message);
        }
        this.gestureAdapter?.handleMessage(message);
      },
      onError: (error, fatal) => {
        this.inputModePanel?.setError(error.message, fatal);
      },
    });
    this.inputModeManager = inputModeManager;
    this.inputModePanel = inputModePanel;
    this.gestureAdapter = gestureAdapter;
    this.gestureClient = gestureClient;
    this.unsubscribeInputMode = inputModeManager.subscribe((mode) =>
      this.applyInputMode(mode),
    );
    window.addEventListener('blur', this.handleGestureBlur);
    document.addEventListener('visibilitychange', this.handleGestureVisibility);

    const loop = new GameLoop(
      (delta, elapsed) => this.tick(delta, elapsed),
      () => {
        if (this.renderer && this.scene && this.camera) {
          this.renderer.render(this.scene, this.camera);
        }
      },
    );

    this.renderer = renderer;
    this.scene = scene;
    this.camera = camera;
    this.cameraController = cameraController;
    this.environment = environment;
    this.hud = hud;
    this.cameraSelector = cameraSelector;
    this.overlay = overlay;
    this.loop = loop;

    let physics: PhysicsWorld;
    try {
      // The world must exist before any physics-dependent entity is created.
      physics = await PhysicsWorld.create();
    } catch (error) {
      this.stop();
      throw error;
    }

    const sync = new PhysicsSync();
    scene.add(sync.root);
    this.physics = physics;
    this.sync = sync;

    const ground = physics.createGround(GROUND_Y);
    sync.register({ label: 'ground', ...ground, dynamic: false });

    this.unsubscribeCollisions = physics.onCollision((event) => {
      this.handleCollision(event.colliderA, event.colliderB, event.started);
    });

    this.loadLevel(0);

    if (import.meta.env.DEV) {
      this.launcher = new PhysicsTestLauncher({
        launch: () => this.spawnTestProjectile(),
        reset: () => this.restartLevel(),
      });
      this.launcher.attach();
      this.refreshDebug();
    }

    loop.start();
  }

  stop(): void {
    this.loop?.stop();
    this.loop = null;

    this.launcher?.dispose();
    this.launcher = null;

    window.removeEventListener('blur', this.handleGestureBlur);
    document.removeEventListener('visibilitychange', this.handleGestureVisibility);
    this.unsubscribeInputMode?.();
    this.unsubscribeInputMode = null;
    this.gestureAdapter?.cancelActive();
    this.gestureClient?.dispose();
    this.gestureAdapter = null;
    this.gestureClient = null;
    this.inputModePanel?.dispose();
    this.inputModePanel = null;
    this.inputModeManager?.dispose();
    this.inputModeManager = null;

    this.teardownLevel();

    this.unsubscribeCollisions?.();
    this.unsubscribeCollisions = null;

    this.sync?.dispose();
    this.sync = null;

    this.physics?.dispose();
    this.physics = null;

    this.cameraSelector?.dispose();
    this.cameraSelector = null;

    this.overlay?.dispose();
    this.overlay = null;

    this.hud?.dispose();
    this.hud = null;

    this.cameraController?.dispose();
    this.cameraController = null;

    if (this.environment) {
      this.scene?.remove(this.environment.group);
      this.environment.dispose();
      this.environment = null;
    }

    this.renderer?.dispose();
    this.renderer = null;
    this.scene = null;
    this.camera = null;

    this.root.replaceChildren();
    this.started = false;
  }

  /** Sum of the best score achieved on each completed level this session. */
  get sessionScore(): number {
    let total = 0;
    for (const score of this.bestScores.values()) {
      total += score;
    }
    return total;
  }

  get levelIndex(): number {
    return this.currentLevelIndex;
  }

  /** Number of levels defined in the catalogue. */
  get levelCount(): number {
    return LEVELS.length;
  }

  // ---- Level lifecycle -------------------------------------------------

  private loadLevel(index: number): void {
    if (
      this.loading ||
      !this.physics ||
      !this.sync ||
      !this.scene ||
      !this.hud ||
      !this.cameraController ||
      !this.cameraSelector ||
      !this.overlay
    ) {
      return;
    }
    if (index < 0 || index >= LEVELS.length) {
      return;
    }

    this.loading = true;
    try {
      this.gestureAdapter?.cancelActive();
      this.gestureClient?.sendReset();
      this.teardownLevel();
      this.currentLevelIndex = index;
      const config = LEVELS[index];
      this.buildLevel(config);
      this.cameraController.setLevelBounds(this.level?.bounds ?? null);
      this.overlay.hide();
      this.cameraController.resetTo('side');
      this.cameraSelector.setActive('side');
      this.hud.setLevel(config.name);
      this.hud.setShots(0, config.maxShots);
      this.hud.setTargets(0, config.monkeys.length);
      this.hud.setScore(0);
      this.levelState?.setStatus('ready');
      this.session?.markReady();
      this.refreshDebug();
    } finally {
      this.loading = false;
    }
  }

  private buildLevel(config: LevelConfig): void {
    const physics = this.physics!;
    const sync = this.sync!;
    const scene = this.scene!;

    const level = createLevel(config);
    scene.add(level.group);
    level.group.updateMatrixWorld(true);
    this.level = level;

    for (const piece of level.pieces) {
      if (piece.physics === 'none') {
        continue;
      }
      const dynamic = piece.physics === 'dynamic';
      const block = createBlockBody(physics.rapier, physics.world, {
        object: piece.object,
        kind: piece.kind,
        size: piece.size,
        dynamic,
      });
      const entity = sync.register({
        label: piece.kind,
        ...block,
        object: piece.object,
        dynamic,
        attachObject: dynamic,
      });
      this.levelBodies.push(block.body);
      this.levelEntities.push(entity);
    }
    sync.sync();

    const targets = new TargetManager();
    if (this.hud) {
      this.hud.setTargets(0, config.monkeys.length);
    }
    // Monkeys stand on the fort but defend it: turn each one to face the
    // incoming projectile (the slingshot) unless the level data overrides it.
    const slingshotPosition = level.slingshot.getWorldPosition(new THREE.Vector3());
    for (const placement of config.monkeys) {
      const feet = this.monkeyWorldFeet(level, placement.position);
      const monkey = new Monkey(physics.rapier, physics.world, {
        id: `${config.id}-${placement.id}`,
        feet,
        facing: placement.facing ?? yawToward(feet, slingshotPosition),
      });
      const entity = sync.register({
        label: 'monkey',
        body: monkey.body,
        collider: monkey.collider,
        object: monkey.object,
        dynamic: true,
        attachObject: true,
      });
      this.monkeyColliders.set(monkey.collider.handle, monkey);
      this.levelBodies.push(monkey.body);
      this.levelEntities.push(entity);
      targets.register(monkey);
    }
    sync.sync();

    this.launchPoint = level.projectile.getWorldPosition(new THREE.Vector3());

    const levelState = new LevelState(config.maxShots);
    const scorer = new ScoreKeeper(config.scoring);
    const preview = new TrajectoryPreview({
      gravity: new THREE.Vector3(
        PHYSICS_CONFIG.gravity.x,
        PHYSICS_CONFIG.gravity.y,
        PHYSICS_CONFIG.gravity.z,
      ),
      stopY: GROUND_Y + config.projectileRadius,
    });

    const session = new GameSession({
      levelState,
      targets,
      scorer,
      config,
      onTargetsChanged: (defeated, total) => this.hud?.setTargets(defeated, total),
      onScoreChanged: (score) => this.hud?.setScore(score),
      onStatusChanged: (status) => {
        if (status === 'victory' || status === 'defeat' || status === 'resolving') {
          this.slingshot?.cancelAim();
          this.gestureAdapter?.cancelActive();
          this.gestureClient?.sendReset();
        }
      },
      onVictory: (result) => this.handleVictory(result),
      onDefeat: (result) => this.handleDefeat(result),
    });

    this.targets = targets;
    this.scorer = scorer;
    this.levelState = levelState;
    this.session = session;

    const slingshot = new SlingshotController({
      camera: this.camera!,
      domElement: this.renderer!.domElement,
      scene,
      slingshot: level.slingshotModel,
      loadedVisual: level.projectile,
      rapier: physics.rapier,
      world: physics.world,
      sync,
      preview,
      levelState,
      hud: this.hud!,
      cameraController: this.cameraController!,
      projectileRadius: config.projectileRadius,
      onShotFired: () => this.session?.notifyShotFired(),
    });
    slingshot.setExternalInputEnabled(this.inputModeManager?.mode === 'gesture');
    this.slingshot = slingshot;
  }

  private teardownLevel(): void {
    const session = this.session;
    const slingshot = this.slingshot;
    const level = this.level;

    if (session) {
      session.dispose();
      if (this.levelState && !this.levelState.isFinished) {
        this.levelState.setStatus('loading');
      }
    }
    this.session = null;
    this.scorer = null;

    if (slingshot) {
      slingshot.dispose();
    }
    this.slingshot = null;

    for (const shot of this.testShots.splice(0, this.testShots.length)) {
      this.despawnTestShot(shot);
    }

    if (level && this.sync && this.physics) {
      // Move dynamic block and monkey visuals back under the level so its
      // disposal pass frees their geometry and materials.
      this.sync.collectObjects(level.group);
    }

    for (const entity of this.levelEntities) {
      this.sync?.unregister(entity);
    }
    this.levelEntities.length = 0;

    if (this.physics) {
      for (const body of this.levelBodies) {
        this.physics.world.removeRigidBody(body);
      }
    }
    this.levelBodies.length = 0;

    if (level) {
      this.scene?.remove(level.group);
      level.dispose();
    }
    this.level = null;

    this.levelState = null;
    this.targets = null;
    this.monkeyColliders.clear();
    this.launchPoint = null;
    this.collisionLog.length = 0;
  }

  private monkeyWorldFeet(level: Level, position: readonly [number, number, number]): THREE.Vector3 {
    const [pivotX, pivotZ] = level.config.target.pivot;
    const local = new THREE.Vector3(
      position[0] - pivotX,
      position[1],
      position[2] - pivotZ,
    );
    level.target.updateWorldMatrix(true, false);
    return level.target.localToWorld(local);
  }

  private handleVictory(result: LevelResult): void {
    const best = this.bestScores.get(result.levelId) ?? 0;
    if (result.score > best) {
      this.bestScores.set(result.levelId, result.score);
    }
    const isFinal = this.currentLevelIndex >= LEVELS.length - 1;
    const hasNext = this.currentLevelIndex < LEVELS.length - 1;
    this.overlay?.showVictory(result, { hasNext, isFinal });
  }

  private handleDefeat(result: LevelResult): void {
    this.overlay?.showDefeat(result);
  }

  private goToNextLevel(): void {
    if (this.currentLevelIndex >= LEVELS.length - 1) {
      return;
    }
    this.loadLevel(this.currentLevelIndex + 1);
  }

  private restartLevel(): void {
    this.loadLevel(this.currentLevelIndex);
  }

  private applyInputMode(mode: InputMode): void {
    this.inputModePanel?.setMode(mode);
    const usesGesture = mode === 'gesture';
    this.slingshot?.setExternalInputEnabled(usesGesture);
    if (usesGesture) {
      this.gestureClient?.connect();
      return;
    }
    this.gestureAdapter?.cancelActive();
    this.gestureClient?.disconnect();
  }

  private readonly handleGestureBlur = (): void => {
    this.gestureAdapter?.cancelActive();
    this.gestureClient?.sendReset();
  };

  private readonly handleGestureVisibility = (): void => {
    if (document.hidden) {
      this.gestureAdapter?.cancelActive();
      this.gestureClient?.sendReset();
    }
  };

  // ---- Frame loop ------------------------------------------------------

  private tick(delta: number, elapsed: number): void {
    this.physics?.step();
    this.sync?.sync();

    if (this.session) {
      const context = {
        activeProjectiles: this.slingshot?.hasActiveProjectiles() ?? false,
        worldQuiet: this.sync?.isQuiet() ?? true,
      };
      this.session.update(delta, context);
    }

    this.slingshot?.update(delta);
    this.environment?.update(delta, elapsed);
    this.cameraController?.update(delta);
  }

  // ---- Collisions ------------------------------------------------------

  private handleCollision(colliderA: number, colliderB: number, started: boolean): void {
    const a = this.sync?.getByCollider(colliderA) ?? null;
    const b = this.sync?.getByCollider(colliderB) ?? null;
    const aLabel = a?.label ?? 'unknown';
    const bLabel = b?.label ?? 'unknown';
    if (import.meta.env.DEV) {
      // Verification-only history; keeping it out of production avoids an
      // object allocation for every contact and contact-end event.
      this.collisionLog.push({ a: aLabel, b: bLabel, started });
      if (this.collisionLog.length > 200) {
        this.collisionLog.splice(0, this.collisionLog.length - 200);
      }
    }

    if (!started) {
      return;
    }
    if (aLabel === 'monkey' && bLabel === 'projectile') {
      this.monkeyColliders.get(colliderA)?.markHit();
    } else if (bLabel === 'monkey' && aLabel === 'projectile') {
      this.monkeyColliders.get(colliderB)?.markHit();
    }
  }

  // ---- Dev helpers -----------------------------------------------------

  /** Dev-only: fires a physics test shot from the pouch along +X. */
  spawnTestProjectile(): PhysicsEntity | null {
    const physics = this.physics;
    const sync = this.sync;
    if (!physics || !sync || !this.launchPoint) {
      return null;
    }

    const projectile = new DynamicProjectile(physics.rapier, physics.world, {
      position: { x: this.launchPoint.x, y: this.launchPoint.y, z: this.launchPoint.z },
      velocity: PHYSICS_CONFIG.testLauncher.velocity,
    });
    const entity = sync.register({
      label: 'projectile',
      body: projectile.body,
      collider: projectile.collider,
      object: projectile.object,
      dynamic: true,
      attachObject: true,
    });
    sync.sync();

    this.testShots.push({ projectile, entity });
    while (this.testShots.length > PHYSICS_CONFIG.testLauncher.maxProjectiles) {
      const oldest = this.testShots.shift();
      if (oldest) {
        this.despawnTestShot(oldest);
      }
    }
    return entity;
  }

  private despawnTestShot(shot: TestShot): void {
    if (!this.physics || !this.sync) {
      return;
    }
    shot.projectile.dispose(this.physics.world);
    this.sync.unregister(shot.entity);
  }

  /** Dev/verification: applies a strong impulse to knock a monkey off. */
  knockMonkey(id: string): boolean {
    const monkey = this.findMonkey(id);
    if (!monkey) {
      return false;
    }
    monkey.body.applyImpulse({ x: 900, y: 280, z: 0 }, true);
    return true;
  }

  /** Dev/verification: teleports a monkey below its defeat line. */
  dropMonkey(id: string): boolean {
    const monkey = this.findMonkey(id);
    if (!monkey) {
      return false;
    }
    const t = monkey.body.translation();
    // Move clear of the fort so the body settles on open ground rather than
    // jittering inside structure colliders while the win condition waits.
    monkey.body.setTranslation({ x: t.x - 10, y: monkey.defeatY - 2.5, z: t.z }, true);
    monkey.body.setLinvel({ x: 0, y: 0, z: 0 }, true);
    monkey.body.setAngvel({ x: 0, y: 0, z: 0 }, true);
    return true;
  }

  private findMonkey(id: string): Monkey | undefined {
    return this.targets?.getMonkey(id);
  }

  private refreshDebug(): void {
    if (!import.meta.env.DEV) {
      return;
    }
    (window as unknown as Record<string, unknown>).__debug = {
      THREE,
      game: this,
      cameraController: this.cameraController,
      cameraSelector: this.cameraSelector,
      camera: this.camera,
      scene: this.scene,
      hud: this.hud,
      overlay: this.overlay,
      loop: this.loop,
      renderer: this.renderer?.renderer,
      presets: CAMERA_PRESETS,
      physics: this.physics,
      sync: this.sync,
      level: this.level,
      slingshot: this.slingshot,
      levelState: this.levelState,
      session: this.session,
      targets: this.targets,
      scorer: this.scorer,
      inputModeManager: this.inputModeManager,
      gestureClient: this.gestureClient,
      gestureAdapter: this.gestureAdapter,
      inputModePanel: this.inputModePanel,
      setInputMode: (mode: InputMode) => this.inputModeManager?.setMode(mode),
      levelIndex: this.currentLevelIndex,
      levelCount: LEVELS.length,
      sessionScore: () => this.sessionScore,
      physicsConfig: PHYSICS_CONFIG,
      testShots: this.testShots,
      collisionLog: this.collisionLog,
      spawnTestProjectile: () => this.spawnTestProjectile(),
      resetPhysics: () => this.restartLevel(),
      loadLevel: (index: number) => this.loadLevel(index),
      knockMonkey: (id: string) => this.knockMonkey(id),
      dropMonkey: (id: string) => this.dropMonkey(id),
    };
  }
}
