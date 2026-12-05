import { afterEach, describe, expect, it, vi } from 'vitest';
import { GestureInputClient } from '../../src/input/GestureInputClient';
import type { GestureConnectionStatus } from '../../src/input/GestureInputClient';
import type { GestureServerMessage } from '../../src/input/gestureProtocol';
import {
  buildGestureCalibrateMessage,
  buildGestureResetMessage,
} from '../../src/input/gestureProtocol';
import { FakeWebSocket, hello, release, socketFactory, state } from './fixtures';

function setup(options: {
  reconnectDelayMs?: number;
  handshakeTimeoutMs?: number;
  autoReconnect?: boolean;
} = {}) {
  const sockets: FakeWebSocket[] = [];
  const statuses: GestureConnectionStatus[] = [];
  const messages: GestureServerMessage[] = [];
  const errors: { message: string; fatal: boolean }[] = [];
  const client = new GestureInputClient({
    webSocketFactory: socketFactory(sockets),
    reconnectDelayMs: options.reconnectDelayMs ?? 10,
    handshakeTimeoutMs: options.handshakeTimeoutMs ?? 50,
    autoReconnect: options.autoReconnect ?? true,
    onStatus: (status) => statuses.push(status),
    onMessage: (message) => messages.push(message),
    onError: (error, fatal) => errors.push({ message: error.message, fatal }),
  });
  return { client, sockets, statuses, messages, errors };
}

afterEach(() => {
  vi.useRealTimers();
});

describe('GestureInputClient', () => {
  it('completes the handshake only after a valid hello', () => {
    const { client, sockets, statuses, messages } = setup();
    client.connect();
    expect(client.status).toBe('connecting');
    expect(sockets).toHaveLength(1);

    sockets[0].open();
    expect(client.status).toBe('connecting');

    sockets[0].receive(JSON.stringify(hello()));
    expect(client.status).toBe('connected');
    expect(client.hello).toMatchObject({ service: 'monkey-sling-gesture' });
    expect(client.lastSequence).toBe(0);
    expect(messages.map((m) => m.type)).toEqual(['hello']);
    expect(statuses).toEqual(['connecting', 'connected']);
  });

  it('treats a malformed frame as fatal and stops reconnecting', () => {
    vi.useFakeTimers();
    const { client, sockets, errors } = setup();

    client.connect();
    sockets[0].open();
    sockets[0].receive('{not json');

    expect(client.status).toBe('protocol-error');
    expect(sockets[0].readyState).toBe(3);
    expect(errors.at(-1)).toMatchObject({ fatal: true });
    vi.advanceTimersByTime(500);
    expect(sockets).toHaveLength(1);
  });

  it('allows a manual retry after a fatal protocol error', () => {
    const { client, sockets } = setup({ autoReconnect: false });

    client.connect();
    sockets[0].open();
    sockets[0].receive(JSON.stringify({ ...hello(), service: 'someone-else' }));

    expect(client.status).toBe('protocol-error');
    expect(client.hello).toBeNull();

    client.connect();
    expect(sockets).toHaveLength(2);
    expect(client.status).toBe('connecting');
  });

  it('rejects state before hello, binary frames, and duplicate hellos', () => {
    const { client, sockets, errors } = setup({ autoReconnect: false });

    client.connect();
    sockets[0].open();
    sockets[0].receive(JSON.stringify(state(1)));
    expect(errors.at(-1)?.fatal).toBe(true);
    expect(client.status).toBe('protocol-error');

    const second = setup({ autoReconnect: false });
    second.client.connect();
    second.sockets[0].open();
    second.sockets[0].receive(new ArrayBuffer(0));
    expect(second.errors.at(-1)?.fatal).toBe(true);

    const third = setup({ autoReconnect: false });
    third.client.connect();
    third.sockets[0].open();
    third.sockets[0].receive(JSON.stringify(hello()));
    third.sockets[0].receive(JSON.stringify(hello()));
    expect(third.errors.at(-1)).toMatchObject({ fatal: false });
    expect(third.client.status).toBe('connected');
  });

  it('drops stale and duplicate sequences without disconnecting', () => {
    const { client, sockets, messages, errors } = setup({ autoReconnect: false });

    client.connect();
    sockets[0].open();
    sockets[0].receive(JSON.stringify(hello()));
    sockets[0].receive(JSON.stringify(state(5)));
    sockets[0].receive(JSON.stringify(state(5)));
    sockets[0].receive(JSON.stringify(state(4)));

    expect(client.status).toBe('connected');
    expect(client.lastSequence).toBe(5);
    expect(messages.map((m) => m.type)).toEqual(['hello', 'state']);
    expect(errors).toHaveLength(2);
    expect(errors.every((e) => !e.fatal)).toBe(true);
  });

  it('sends reset only to a live, handshaken socket', () => {
    const { client, sockets } = setup({ autoReconnect: false });

    client.connect();
    sockets[0].open();
    expect(client.sendReset()).toBe(false);

    sockets[0].receive(JSON.stringify(hello()));
    expect(client.sendReset()).toBe(true);
    expect(sockets[0].sent).toEqual([buildGestureResetMessage()]);

    client.disconnect();
    expect(client.sendReset()).toBe(false);
  });

  it('sends calibrate only after the handshake on an open socket', () => {
    const { client, sockets } = setup({ autoReconnect: false });

    client.connect();
    expect(client.sendCalibrate()).toBe(false);

    sockets[0].open();
    expect(client.sendCalibrate()).toBe(false);

    sockets[0].receive(JSON.stringify(hello()));
    expect(client.sendCalibrate()).toBe(true);
    expect(client.sendCalibrate()).toBe(true);
    expect(sockets[0].sent).toEqual([
      buildGestureCalibrateMessage(),
      buildGestureCalibrateMessage(),
    ]);

    sockets[0].close();
    expect(client.sendCalibrate()).toBe(false);
  });

  it('closes the handshake window and retries when hello never arrives', () => {
    vi.useFakeTimers();
    const { client, sockets, errors } = setup({
      reconnectDelayMs: 10,
      handshakeTimeoutMs: 50,
    });

    client.connect();
    sockets[0].open();
    vi.advanceTimersByTime(49);
    expect(sockets[0].readyState).toBe(1);

    vi.advanceTimersByTime(1);
    expect(sockets[0].readyState).toBe(3);
    expect(errors.at(-1)).toMatchObject({ fatal: false });
    expect(client.status).toBe('disconnected');

    vi.advanceTimersByTime(10);
    expect(sockets).toHaveLength(2);
    expect(client.status).toBe('connecting');
  });

  it('reconnects after an unexpected close and resets sequence per hello', () => {
    vi.useFakeTimers();
    const { client, sockets } = setup({ reconnectDelayMs: 10 });

    client.connect();
    sockets[0].open();
    sockets[0].receive(JSON.stringify(hello()));
    sockets[0].receive(JSON.stringify(state(9)));
    expect(client.lastSequence).toBe(9);

    sockets[0].close();
    expect(client.status).toBe('disconnected');
    expect(client.hello).toBeNull();

    vi.advanceTimersByTime(10);
    expect(sockets).toHaveLength(2);
    sockets[1].open();
    sockets[1].receive(JSON.stringify(hello()));
    expect(client.lastSequence).toBe(0);
    sockets[1].receive(JSON.stringify(state(1)));
    expect(client.lastSequence).toBe(1);
  });

  it('stops reconnecting once disconnected explicitly', () => {
    vi.useFakeTimers();
    const { client, sockets, statuses } = setup({ reconnectDelayMs: 10 });

    client.connect();
    sockets[0].open();
    client.disconnect();
    expect(sockets[0].readyState).toBe(3);

    vi.advanceTimersByTime(500);
    expect(sockets).toHaveLength(1);
    expect(statuses.at(-1)).toBe('disconnected');

    client.dispose();
    expect(client.status).toBe('idle');
  });
});
