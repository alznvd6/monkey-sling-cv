import {
  DEFAULT_GESTURE_WS_URL,
  GESTURE_SERVICE_NAME,
  GestureProtocolError,
  buildGestureCalibrateMessage,
  buildGestureResetMessage,
  parseGestureMessage,
} from './gestureProtocol';
import type {
  GestureHelloMessage,
  GestureServerMessage,
} from './gestureProtocol';

export type GestureConnectionStatus =
  | 'idle'
  | 'connecting'
  | 'connected'
  | 'disconnected'
  | 'error'
  | 'protocol-error';

export interface GestureInputClientOptions {
  url?: string;
  reconnectDelayMs?: number;
  handshakeTimeoutMs?: number;
  autoReconnect?: boolean;
  /** Injectable for tests; defaults to the browser WebSocket. */
  webSocketFactory?: (url: string) => WebSocket;
  onStatus?: (status: GestureConnectionStatus) => void;
  onMessage?: (message: GestureServerMessage) => void;
  onError?: (error: Error, fatal: boolean) => void;
}

/**
 * Owns the single WebSocket to the local Python service. It validates every
 * frame, enforces the handshake and sequence order, and reconnects with a
 * delay. It never applies gameplay state; GestureInputAdapter does that.
 */
export class GestureInputClient {
  private readonly url: string;
  private readonly reconnectDelayMs: number;
  private readonly handshakeTimeoutMs: number;
  private readonly autoReconnect: boolean;
  private readonly factory: (url: string) => WebSocket;
  private readonly onStatus: (status: GestureConnectionStatus) => void;
  private readonly onMessage: (message: GestureServerMessage) => void;
  private readonly onError: (error: Error, fatal: boolean) => void;

  private socket: WebSocket | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private handshakeTimer: ReturnType<typeof setTimeout> | null = null;
  private wanted = false;
  private fatal = false;
  private helloReceived = false;
  private lastSeq = 0;
  private statusValue: GestureConnectionStatus = 'idle';
  private helloValue: GestureHelloMessage | null = null;

  constructor(options: GestureInputClientOptions = {}) {
    this.url = options.url ?? DEFAULT_GESTURE_WS_URL;
    this.reconnectDelayMs = options.reconnectDelayMs ?? 2000;
    this.handshakeTimeoutMs = options.handshakeTimeoutMs ?? 4000;
    this.autoReconnect = options.autoReconnect ?? true;
    this.factory =
      options.webSocketFactory ?? ((url) => new WebSocket(url));
    this.onStatus = options.onStatus ?? (() => undefined);
    this.onMessage = options.onMessage ?? (() => undefined);
    this.onError = options.onError ?? (() => undefined);
  }

  get status(): GestureConnectionStatus {
    return this.statusValue;
  }

  get hello(): GestureHelloMessage | null {
    return this.helloValue;
  }

  get lastSequence(): number {
    return this.lastSeq;
  }

  connect(): void {
    if (this.socket) {
      return;
    }
    this.wanted = true;
    this.fatal = false;
    this.setStatus('connecting');
    this.openSocket();
  }

  disconnect(): void {
    this.wanted = false;
    this.fatal = false;
    this.clearTimers();
    this.helloReceived = false;
    this.helloValue = null;
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      this.detach(socket);
      try {
        socket.close(1000, 'client disconnected');
      } catch {
        // Closing an already-closed socket is harmless.
      }
    }
    this.setStatus('disconnected');
  }

  dispose(): void {
    this.disconnect();
    this.setStatus('idle');
  }

  /** Commands the Python service to recalibrate and cancel any live pull. */
  sendReset(): boolean {
    return this.sendCommand(buildGestureResetMessage());
  }

  /** Starts the guided three-axis calibration on a live, handshaken socket. */
  sendCalibrate(): boolean {
    return this.sendCommand(buildGestureCalibrateMessage());
  }

  private sendCommand(payload: string): boolean {
    const socket = this.socket;
    if (!socket || !this.helloReceived || socket.readyState !== 1) {
      return false;
    }
    try {
      socket.send(payload);
      return true;
    } catch {
      return false;
    }
  }

  private openSocket(): void {
    if (!this.wanted || this.socket) {
      return;
    }
    let socket: WebSocket;
    try {
      socket = this.factory(this.url);
    } catch (error) {
      this.failConnection(error, false);
      return;
    }
    this.socket = socket;
    socket.onopen = () => {
      if (this.socket !== socket) {
        return;
      }
      this.startHandshakeTimer(socket);
    };
    socket.onmessage = (event) => {
      if (this.socket !== socket) {
        return;
      }
      this.receive(event.data);
    };
    socket.onerror = () => {
      if (this.socket !== socket) {
        return;
      }
      this.reportError(new Error('Gesture service connection error'), false);
      this.setStatus('error');
    };
    socket.onclose = () => {
      if (this.socket !== socket) {
        return;
      }
      this.socket = null;
      this.clearTimers();
      this.helloReceived = false;
      this.helloValue = null;
      if (this.fatal) {
        return;
      }
      this.setStatus('disconnected');
      if (this.wanted && this.autoReconnect) {
        this.scheduleReconnect();
      }
    };
  }

  private receive(data: unknown): void {
    if (typeof data !== 'string') {
      this.fatalProtocolError('binary gesture messages are not supported');
      return;
    }
    let message: GestureServerMessage;
    try {
      message = parseGestureMessage(data);
    } catch (error) {
      const reason = error instanceof Error ? error.message : 'invalid message';
      this.fatalProtocolError(reason);
      return;
    }

    if (message.type === 'hello') {
      if (this.helloReceived) {
        this.reportError(new GestureProtocolError('duplicate hello'), false);
        return;
      }
      if (message.service !== GESTURE_SERVICE_NAME) {
        this.fatalProtocolError('unexpected gesture service name');
        return;
      }
      this.helloReceived = true;
      this.helloValue = message;
      this.lastSeq = 0;
      this.clearHandshakeTimer();
      this.setStatus('connected');
      this.onMessage(message);
      return;
    }

    if (!this.helloReceived) {
      this.fatalProtocolError('state arrived before hello');
      return;
    }

    if (message.seq <= this.lastSeq) {
      this.reportError(
        new GestureProtocolError(
          `stale or duplicate sequence ${message.seq}`,
        ),
        false,
      );
      return;
    }
    this.lastSeq = message.seq;
    this.onMessage(message);
  }

  private startHandshakeTimer(socket: WebSocket): void {
    this.clearHandshakeTimer();
    this.handshakeTimer = setTimeout(() => {
      this.handshakeTimer = null;
      if (this.socket !== socket || this.helloReceived) {
        return;
      }
      this.reportError(
        new Error('gesture service did not complete the handshake'),
        false,
      );
      try {
        socket.close(1000, 'handshake timeout');
      } catch {
        // The close handler will retry.
      }
    }, this.handshakeTimeoutMs);
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer !== null) {
      return;
    }
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      if (this.wanted && !this.socket && !this.fatal) {
        this.setStatus('connecting');
        this.openSocket();
      }
    }, this.reconnectDelayMs);
  }

  private failConnection(error: unknown, fatal: boolean): void {
    const normalised = error instanceof Error ? error : new Error(String(error));
    this.reportError(normalised, fatal);
    this.setStatus(fatal ? 'protocol-error' : 'error');
    if (fatal) {
      this.fatal = true;
      this.wanted = false;
    }
    if (this.wanted && this.autoReconnect) {
      this.scheduleReconnect();
    }
  }

  private fatalProtocolError(reason: string): void {
    const error = new GestureProtocolError(reason);
    this.fatal = true;
    this.wanted = false;
    this.clearTimers();
    this.reportError(error, true);
    this.setStatus('protocol-error');
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      this.detach(socket);
      try {
        socket.close(1000, 'protocol error');
      } catch {
        // Nothing else to do once the socket is detached.
      }
    }
  }

  private reportError(error: Error, fatal: boolean): void {
    this.onError(error, fatal);
  }

  private setStatus(status: GestureConnectionStatus): void {
    if (this.statusValue === status) {
      return;
    }
    this.statusValue = status;
    this.onStatus(status);
  }

  private clearTimers(): void {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.clearHandshakeTimer();
  }

  private clearHandshakeTimer(): void {
    if (this.handshakeTimer !== null) {
      clearTimeout(this.handshakeTimer);
      this.handshakeTimer = null;
    }
  }

  private detach(socket: WebSocket): void {
    socket.onopen = null;
    socket.onmessage = null;
    socket.onerror = null;
    socket.onclose = null;
  }
}
