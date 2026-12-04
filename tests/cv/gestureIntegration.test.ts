import { describe, expect, it } from 'vitest';
import { GestureInputAdapter } from '../../src/input/GestureInputAdapter';
import type { GestureAimTarget } from '../../src/input/GestureInputAdapter';
import { GestureInputClient } from '../../src/input/GestureInputClient';
import { FakeWebSocket, cancel, hello, release, socketFactory, state } from './fixtures';

interface Harness {
  client: GestureInputClient;
  adapter: GestureInputAdapter;
  socket: FakeWebSocket;
  launches: number;
  cancels: number;
  lastDraw: { power: number; steeringX: number; steeringY: number } | null;
}

function connectHarness(): Harness {
  const sockets: FakeWebSocket[] = [];
  const counts = { launches: 0, cancels: 0 };
  const harness = {
    launches: 0,
    cancels: 0,
    lastDraw: null,
  } as unknown as Harness;

  const target: GestureAimTarget = {
    beginGestureAim: () => true,
    updateGestureDraw: (power, steeringX, steeringY) => {
      harness.lastDraw = { power, steeringX, steeringY };
    },
    releaseGestureAim: () => {
      counts.launches += 1;
      harness.launches = counts.launches;
    },
    cancelGestureAim: () => {
      counts.cancels += 1;
      harness.cancels = counts.cancels;
    },
  };

  const adapter = new GestureInputAdapter({ target });
  const client = new GestureInputClient({
    webSocketFactory: socketFactory(sockets),
    reconnectDelayMs: 5,
    handshakeTimeoutMs: 100,
    onMessage: (message) => adapter.handleMessage(message),
  });
  client.connect();
  sockets[0].open();
  sockets[0].receive(JSON.stringify(hello()));

  harness.client = client;
  harness.adapter = adapter;
  harness.socket = sockets[0];
  return harness;
}

describe('gesture pipeline (client + adapter)', () => {
  it('turns open -> fist -> pull -> release into exactly one launch', () => {
    const h = connectHarness();

    h.socket.receive(JSON.stringify(state(1, { phase: 'WAIT_FOR_OPEN_PALM', gesture: null })));
    h.socket.receive(JSON.stringify(state(2, { phase: 'IDLE', power: 0 })));
    h.socket.receive(JSON.stringify(state(3, { phase: 'PULLING', power: 0.55 })));
    h.socket.receive(JSON.stringify(state(4, { phase: 'PULLING', power: 0.82, steeringX: 0.3 })));
    expect(h.lastDraw).toEqual({ power: 0.82, steeringX: 0.3, steeringY: 0 });

    h.socket.receive(JSON.stringify(release(5, 0.86, 0.3)));

    expect(h.launches).toBe(1);
    expect(h.cancels).toBe(0);
    expect(h.lastDraw).toEqual({ power: 0.86, steeringX: 0.3, steeringY: 0 });
    h.client.dispose();
  });

  it('turns pull -> cancel -> release into zero launches', () => {
    const h = connectHarness();

    h.socket.receive(JSON.stringify(state(1, { phase: 'PULLING', power: 0.7 })));
    h.socket.receive(JSON.stringify(cancel(2, 'tracking lost')));
    h.socket.receive(JSON.stringify(release(3, 0.9, 0)));

    expect(h.launches).toBe(0);
    expect(h.cancels).toBe(1);
    h.client.dispose();
  });

  it('turns pull -> drop to idle -> release into zero launches', () => {
    const h = connectHarness();

    h.socket.receive(JSON.stringify(state(1, { phase: 'PULLING', power: 0.7 })));
    h.socket.receive(JSON.stringify(state(2, { phase: 'IDLE', power: 0 })));
    h.socket.receive(JSON.stringify(release(3, 0.9, 0)));

    expect(h.launches).toBe(0);
    expect(h.cancels).toBe(1);
    h.client.dispose();
  });

  it('blocks a release after the app cancels the draw on disconnect', () => {
    const h = connectHarness();

    h.socket.receive(JSON.stringify(state(1, { phase: 'PULLING', power: 0.7 })));
    h.adapter.cancelActive();
    h.socket.receive(JSON.stringify(release(2, 0.9, 0)));

    expect(h.launches).toBe(0);
    expect(h.cancels).toBe(1);
    h.client.dispose();
  });

  it('ignores duplicate and stale sequences end to end', () => {
    const h = connectHarness();

    h.socket.receive(JSON.stringify(state(1, { phase: 'PULLING', power: 0.6 })));
    h.socket.receive(JSON.stringify(state(1, { phase: 'PULLING', power: 0.9 })));
    expect(h.lastDraw).toEqual({ power: 0.6, steeringX: 0, steeringY: 0 });

    h.socket.receive(JSON.stringify(release(2, 0.8, 0)));
    h.socket.receive(JSON.stringify(release(2, 0.8, 0)));

    expect(h.launches).toBe(1);
    h.client.dispose();
  });
});
