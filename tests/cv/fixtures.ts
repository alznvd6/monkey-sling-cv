import type {
  GestureCancelMessage,
  GestureHelloMessage,
  GestureReleaseMessage,
  GestureStateMessage,
} from '../../src/input/gestureProtocol';

export function hello(): GestureHelloMessage {
  return {
    version: 1,
    type: 'hello',
    service: 'monkey-sling-gesture',
    cameraIndex: 0,
    mirrored: true,
  };
}

export function state(
  seq: number,
  overrides: Partial<GestureStateMessage> = {},
): GestureStateMessage {
  return {
    version: 1,
    type: 'state',
    seq,
    phase: 'PULLING',
    handPresent: true,
    gesture: 'Closed_Fist',
    confidence: 0.9,
    power: 0.5,
    steeringX: 0,
    steeringY: 0,
    calibrated: true,
    baselineSpan: 150,
    centered: true,
    calibrationMessage: 'Pull the fist toward you',
    calibrating: false,
    calibrationStep: '',
    depthRatio: 1.1,
    elevation: 0.5,
    lateral: 0,
    fps: 30,
    processingMs: 12,
    ...overrides,
  };
}

export function release(
  seq: number,
  power = 0.8,
  steeringX = 0.2,
  steeringY = 0,
): GestureReleaseMessage {
  return {
    version: 1,
    type: 'release',
    seq,
    power,
    steeringX,
    steeringY,
  };
}

export function cancel(seq: number, reason = 'tracking lost'): GestureCancelMessage {
  return {
    version: 1,
    type: 'cancel',
    seq,
    reason,
  };
}

/** Minimal browser WebSocket stand-in with explicit event hooks. */
export class FakeWebSocket {
  readyState = 0;
  readonly sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;

  constructor(readonly url: string) {}

  open(): void {
    this.readyState = 1;
    this.onopen?.();
  }

  receive(data: unknown): void {
    this.onmessage?.({ data });
  }

  fail(): void {
    this.onerror?.();
  }

  close(): void {
    if (this.readyState === 3) {
      return;
    }
    this.readyState = 3;
    this.onclose?.();
  }

  send(data: string): void {
    if (this.readyState !== 1) {
      throw new Error('socket is not open');
    }
    this.sent.push(data);
  }
}

export function socketFactory(sockets: FakeWebSocket[]) {
  return (url: string): WebSocket => {
    const socket = new FakeWebSocket(url);
    sockets.push(socket);
    return socket as unknown as WebSocket;
  };
}
