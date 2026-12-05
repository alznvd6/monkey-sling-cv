/**
 * Versioned browser side of the localhost gesture protocol.
 *
 * Python -> browser messages only. The browser may send `reset` or `calibrate`
 * commands; everything else is rejected by the Python service.
 */

export const GESTURE_PROTOCOL_VERSION = 1;
export const GESTURE_SERVICE_NAME = 'monkey-sling-gesture';
export const DEFAULT_GESTURE_WS_URL = 'ws://127.0.0.1:8765';
export const MAX_GESTURE_MESSAGE_LENGTH = 16_384;

export type GesturePhase = 'WAIT_FOR_OPEN_PALM' | 'IDLE' | 'PULLING' | 'RELEASE';
export type RecognizedGesture = 'Open_Palm' | 'Closed_Fist' | null;

export interface GestureHelloMessage {
  version: typeof GESTURE_PROTOCOL_VERSION;
  type: 'hello';
  service: string;
  cameraIndex: number;
  mirrored: boolean;
}

export interface GestureStateMessage {
  version: typeof GESTURE_PROTOCOL_VERSION;
  type: 'state';
  seq: number;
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
  /** Optional diagnostics added after protocol v1; older servers omit them. */
  calibrating?: boolean;
  calibrationStep?: string;
  depthRatio?: number;
  elevation?: number;
  lateral?: number;
  fps?: number;
  processingMs?: number;
}

export interface GestureReleaseMessage {
  version: typeof GESTURE_PROTOCOL_VERSION;
  type: 'release';
  seq: number;
  power: number;
  steeringX: number;
  steeringY: number;
}

export interface GestureCancelMessage {
  version: typeof GESTURE_PROTOCOL_VERSION;
  type: 'cancel';
  seq: number;
  reason: string;
}

export interface GestureStatusMessage {
  version: typeof GESTURE_PROTOCOL_VERSION;
  type: 'status';
  seq: number;
  level: 'info' | 'error';
  message: string;
}

export type GestureServerMessage =
  | GestureHelloMessage
  | GestureStateMessage
  | GestureReleaseMessage
  | GestureCancelMessage
  | GestureStatusMessage;

export class GestureProtocolError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'GestureProtocolError';
  }
}

const PHASES: ReadonlySet<string> = new Set([
  'WAIT_FOR_OPEN_PALM',
  'IDLE',
  'PULLING',
  'RELEASE',
]);
const GESTURES: ReadonlySet<string> = new Set(['Open_Palm', 'Closed_Fist']);

function fail(message: string): never {
  throw new GestureProtocolError(message);
}

function recordOf(value: unknown): Record<string, unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    fail('message must be a JSON object');
  }
  return value as Record<string, unknown>;
}

function readNumber(
  source: Record<string, unknown>,
  key: string,
  min: number,
  max: number,
): number {
  const value = source[key];
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    fail(`${key} must be a finite number`);
  }
  if (value < min || value > max) {
    fail(`${key} is outside [${min}, ${max}]`);
  }
  return value;
}

function readBoolean(source: Record<string, unknown>, key: string): boolean {
  const value = source[key];
  if (typeof value !== 'boolean') {
    fail(`${key} must be a boolean`);
  }
  return value;
}

function readString(
  source: Record<string, unknown>,
  key: string,
  maxLength: number,
): string {
  const value = source[key];
  if (typeof value !== 'string' || value.length === 0) {
    fail(`${key} must be a non-empty string`);
  }
  if (value.length > maxLength) {
    fail(`${key} is too long`);
  }
  return value;
}

function readSeq(source: Record<string, unknown>): number {
  const seq = source.seq;
  if (typeof seq !== 'number' || !Number.isInteger(seq) || seq < 1) {
    fail('seq must be a positive integer');
  }
  return seq;
}

function readOptionalBoolean(
  source: Record<string, unknown>,
  key: string,
  fallback: boolean,
): boolean {
  const value = source[key];
  if (value === undefined) {
    return fallback;
  }
  if (typeof value !== 'boolean') {
    fail(`${key} must be a boolean`);
  }
  return value;
}

function readOptionalString(
  source: Record<string, unknown>,
  key: string,
  maxLength: number,
): string {
  const value = source[key];
  if (value === undefined) {
    return '';
  }
  if (typeof value !== 'string' || value.length > maxLength) {
    fail(`${key} must be a string of at most ${maxLength} characters`);
  }
  return value;
}

function readOptionalNumber(
  source: Record<string, unknown>,
  key: string,
  min: number,
  max: number,
  fallback: number,
): number {
  const value = source[key];
  if (value === undefined) {
    return fallback;
  }
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    fail(`${key} must be a finite number`);
  }
  if (value < min || value > max) {
    fail(`${key} is outside [${min}, ${max}]`);
  }
  return value;
}

function readPhase(source: Record<string, unknown>): GesturePhase {
  const phase = source.phase;
  if (typeof phase !== 'string' || !PHASES.has(phase)) {
    fail('unknown gesture phase');
  }
  return phase as GesturePhase;
}

function readGesture(source: Record<string, unknown>): RecognizedGesture {
  const gesture = source.gesture;
  if (gesture === null) {
    return null;
  }
  if (typeof gesture !== 'string' || !GESTURES.has(gesture)) {
    fail('unknown gesture name');
  }
  return gesture as Exclude<RecognizedGesture, null>;
}

/** Parses and fully validates one server frame. Never trusts JSON shape. */
export function parseGestureMessage(raw: string): GestureServerMessage {
  if (raw.length > MAX_GESTURE_MESSAGE_LENGTH) {
    fail('message is too large');
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw) as unknown;
  } catch {
    fail('message is not valid JSON');
  }
  const source = recordOf(parsed);
  if (source.version !== GESTURE_PROTOCOL_VERSION) {
    fail('unsupported gesture protocol version');
  }
  const type = source.type;

  if (type === 'hello') {
    return {
      version: GESTURE_PROTOCOL_VERSION,
      type,
      service: readString(source, 'service', 80),
      cameraIndex: (() => {
        const camera = source.cameraIndex;
        if (typeof camera !== 'number' || !Number.isInteger(camera) || camera < 0) {
          fail('cameraIndex must be a non-negative integer');
        }
        return camera;
      })(),
      mirrored: readBoolean(source, 'mirrored'),
    };
  }

  if (type === 'state') {
    const baseline = source.baselineSpan;
    if (
      baseline !== null &&
      (typeof baseline !== 'number' || !Number.isFinite(baseline) || baseline <= 0)
    ) {
      fail('baselineSpan must be null or a positive number');
    }
    return {
      version: GESTURE_PROTOCOL_VERSION,
      type,
      seq: readSeq(source),
      phase: readPhase(source),
      handPresent: readBoolean(source, 'handPresent'),
      gesture: readGesture(source),
      confidence: readNumber(source, 'confidence', 0, 1),
      power: readNumber(source, 'power', 0, 1),
      steeringX: readNumber(source, 'steeringX', -1, 1),
      steeringY: readNumber(source, 'steeringY', -1, 1),
      calibrated: readBoolean(source, 'calibrated'),
      baselineSpan: baseline,
      centered: readBoolean(source, 'centered'),
      calibrationMessage: readString(source, 'calibrationMessage', 500),
      calibrating: readOptionalBoolean(source, 'calibrating', false),
      calibrationStep: readOptionalString(source, 'calibrationStep', 40),
      depthRatio: readOptionalNumber(source, 'depthRatio', 0, 4, 1),
      elevation: readOptionalNumber(source, 'elevation', 0, 1, 0),
      lateral: readOptionalNumber(source, 'lateral', -1, 1, 0),
      fps: readOptionalNumber(source, 'fps', 0, 240, 0),
      processingMs: readOptionalNumber(source, 'processingMs', 0, 1000, 0),
    };
  }

  if (type === 'release') {
    return {
      version: GESTURE_PROTOCOL_VERSION,
      type,
      seq: readSeq(source),
      power: readNumber(source, 'power', 0, 1),
      steeringX: readNumber(source, 'steeringX', -1, 1),
      steeringY: readNumber(source, 'steeringY', -1, 1),
    };
  }

  if (type === 'cancel') {
    return {
      version: GESTURE_PROTOCOL_VERSION,
      type,
      seq: readSeq(source),
      reason: readString(source, 'reason', 200),
    };
  }

  if (type === 'status') {
    const level = source.level;
    if (level !== 'info' && level !== 'error') {
      fail('status level must be info or error');
    }
    return {
      version: GESTURE_PROTOCOL_VERSION,
      type,
      seq: readSeq(source),
      level,
      message: readString(source, 'message', 500),
    };
  }

  return fail('unknown message type');
}

export function buildGestureResetMessage(): string {
  return JSON.stringify({
    version: GESTURE_PROTOCOL_VERSION,
    type: 'reset',
  });
}

export function buildGestureCalibrateMessage(): string {
  return JSON.stringify({
    version: GESTURE_PROTOCOL_VERSION,
    type: 'calibrate',
  });
}
