import type {
  GestureInteraction,
  GesturePhase,
  GestureServerMessage,
  GestureStateMessage,
  RecognizedGesture,
} from './gestureProtocol';

export interface GestureAimTarget {
  /** False when the level cannot accept a draw (reloading, finished, ...). */
  beginGestureAim(): boolean;
  updateGestureDraw(power: number, steeringX: number, steeringY: number): void;
  /** Launches through the same shot pipeline as pointer release. */
  releaseGestureAim(): void;
  /** Returns the pouch to rest without consuming ammo. */
  cancelGestureAim(): void;
}

export interface GestureAdapterTelemetry {
  active: boolean;
  suppressed: boolean;
  phase: GesturePhase;
  handPresent: boolean;
  gesture: RecognizedGesture;
  confidence: number;
  power: number;
  steeringX: number;
  steeringY: number;
  calibrated: boolean;
  baselineSpan: number | null;
  centered: boolean;
  calibrationMessage: string;
  calibrating: boolean;
  calibrationStep: string;
  depthRatio: number;
  elevation: number;
  lateral: number;
  fps: number;
  processingMs: number;
  /** Normalised palm centre in the mirrored camera frame (0..1). */
  handX: number;
  handY: number;
  fingerExtended: number;
  shapeConfidence: number;
  interaction: GestureInteraction;
  ignoredRelease: boolean;
}

export interface GestureInputAdapterOptions {
  target: GestureAimTarget;
  onTelemetry?: (telemetry: GestureAdapterTelemetry) => void;
}

/**
 * Applies validated service messages to the slingshot.
 *
 * Safety invariants:
 * - a release is forwarded only while this adapter owns an active draw;
 * - cancel (tracking loss, mode/camera/level change, disconnect) suppresses
 *   new draws until the service reports a non-PULLING phase;
 * - state frames alone may begin a draw, never launch one.
 */
export class GestureInputAdapter {
  private readonly target: GestureAimTarget;
  private readonly onTelemetry: (telemetry: GestureAdapterTelemetry) => void;

  private activeValue = false;
  private suppressedValue = false;
  private phaseValue: GesturePhase = 'WAIT_FOR_OPEN_PALM';
  private lastState: GestureStateMessage | null = null;
  private ignoredReleaseValue = false;

  constructor(options: GestureInputAdapterOptions) {
    this.target = options.target;
    this.onTelemetry = options.onTelemetry ?? (() => undefined);
  }

  get isActive(): boolean {
    return this.activeValue;
  }

  get isSuppressed(): boolean {
    return this.suppressedValue;
  }

  handleMessage(message: GestureServerMessage): void {
    if (message.type === 'state') {
      this.handleState(message);
      return;
    }
    if (message.type === 'release') {
      this.ignoredReleaseValue = false;
      if (this.activeValue && !this.suppressedValue) {
        this.target.updateGestureDraw(
          message.power,
          message.steeringX,
          message.steeringY,
        );
        this.target.releaseGestureAim();
        this.phaseValue = 'RELEASE';
      } else {
        this.ignoredReleaseValue = true;
      }
      this.activeValue = false;
      this.emit();
      return;
    }
    if (message.type === 'cancel') {
      if (this.activeValue) {
        this.target.cancelGestureAim();
      }
      this.activeValue = false;
      this.suppressedValue = true;
      this.phaseValue = 'WAIT_FOR_OPEN_PALM';
      this.emit();
    }
  }

  /** Lifecycle safety: camera/level/mode change, blur, or disconnect. */
  cancelActive(): void {
    if (this.activeValue) {
      this.target.cancelGestureAim();
    }
    this.activeValue = false;
    this.suppressedValue = true;
    this.emit();
  }

  private handleState(state: GestureStateMessage): void {
    this.lastState = state;
    this.phaseValue = state.phase;
    if (state.phase === 'PULLING') {
      if (!this.suppressedValue) {
        if (!this.activeValue) {
          this.activeValue = this.target.beginGestureAim();
        }
        if (this.activeValue) {
          this.target.updateGestureDraw(
            state.power,
            state.steeringX,
            state.steeringY,
          );
        }
      }
    } else {
      if (this.activeValue) {
        // Missing release (e.g. drop to IDLE) is a cancel, never a shot.
        this.target.cancelGestureAim();
      }
      this.activeValue = false;
      this.suppressedValue = false;
    }
    this.emit();
  }

  private emit(): void {
    const state = this.lastState;
    this.onTelemetry({
      active: this.activeValue,
      suppressed: this.suppressedValue,
      phase: this.phaseValue,
      handPresent: state?.handPresent ?? false,
      gesture: state?.gesture ?? null,
      confidence: state?.confidence ?? 0,
      power: state?.phase === 'PULLING' ? state.power : 0,
      steeringX: state?.phase === 'PULLING' ? state.steeringX : 0,
      steeringY: state?.phase === 'PULLING' ? state.steeringY : 0,
      calibrated: state?.calibrated ?? false,
      baselineSpan: state?.baselineSpan ?? null,
      centered: state?.centered ?? false,
      calibrationMessage: state?.calibrationMessage ?? '',
      calibrating: state?.calibrating ?? false,
      calibrationStep: state?.calibrationStep ?? '',
      depthRatio: state?.depthRatio ?? 1,
      elevation: state?.elevation ?? 0,
      lateral: state?.lateral ?? 0,
      fps: state?.fps ?? 0,
      processingMs: state?.processingMs ?? 0,
      handX: state?.handX ?? 0.5,
      handY: state?.handY ?? 0.5,
      fingerExtended: state?.fingerExtended ?? 0,
      shapeConfidence: state?.shapeConfidence ?? 0,
      interaction: state?.interaction ?? 'IDLE',
      ignoredRelease: this.ignoredReleaseValue,
    });
  }
}
