import { describe, expect, it } from 'vitest';
import {
  GestureProtocolError,
  MAX_GESTURE_MESSAGE_LENGTH,
  buildGestureCalibrateMessage,
  buildGestureResetMessage,
  parseGestureMessage,
} from '../../src/input/gestureProtocol';
import { cancel, hello, release, state } from './fixtures';

function encode(value: unknown): string {
  return JSON.stringify(value);
}

describe('parseGestureMessage', () => {
  it('parses every v1 server message', () => {
    expect(parseGestureMessage(encode(hello()))).toMatchObject({
      type: 'hello',
      service: 'monkey-sling-gesture',
      cameraIndex: 0,
    });
    expect(parseGestureMessage(encode(state(4)))).toMatchObject({
      type: 'state',
      seq: 4,
      phase: 'PULLING',
      power: 0.5,
    });
    expect(parseGestureMessage(encode(release(5)))).toMatchObject({
      type: 'release',
      seq: 5,
      power: 0.8,
    });
    expect(parseGestureMessage(encode(cancel(6)))).toMatchObject({
      type: 'cancel',
      reason: 'tracking lost',
    });
    expect(
      parseGestureMessage(
        encode({
          version: 1,
          type: 'status',
          seq: 7,
          level: 'error',
          message: 'camera busy',
        }),
      ),
    ).toMatchObject({ type: 'status', level: 'error' });
  });

  it('ignores unknown extra fields but rejects unknown types', () => {
    expect(
      parseGestureMessage(encode({ ...state(1), futureField: true })),
    ).toMatchObject({ type: 'state' });
    expect(() =>
      parseGestureMessage(encode({ ...state(1), type: 'launch' })),
    ).toThrow(GestureProtocolError);
  });

  it('rejects wrong versions and missing/duplicate hello fields', () => {
    expect(() =>
      parseGestureMessage(encode({ ...state(1), version: 2 })),
    ).toThrow(/version/);
    expect(() =>
      parseGestureMessage(encode({ ...hello(), service: '' })),
    ).toThrow(/service/);
    expect(() =>
      parseGestureMessage(encode({ ...hello(), cameraIndex: -1 })),
    ).toThrow(/cameraIndex/);
    expect(() =>
      parseGestureMessage(encode({ ...hello(), mirrored: 'yes' })),
    ).toThrow(/mirrored/);
  });

  it('enforces sequence and phase validity', () => {
    expect(() => parseGestureMessage(encode(state(0)))).toThrow(/seq/);
    expect(() => parseGestureMessage(encode(state(1.5)))).toThrow(/seq/);
    expect(() =>
      parseGestureMessage(encode(state(1, { phase: 'UNKNOWN' as never }))),
    ).toThrow(/phase/);
    expect(() =>
      parseGestureMessage(encode(state(1, { gesture: 'Thumbs_Up' as never }))),
    ).toThrow(/gesture/);
  });

  it('enforces numeric ranges instead of clamping arbitrary input', () => {
    expect(() => parseGestureMessage(encode(state(1, { power: 1.2 })))).toThrow(
      /power/,
    );
    expect(() =>
      parseGestureMessage(encode(state(1, { steeringX: -2 }))),
    ).toThrow(/steeringX/);
    expect(() =>
      parseGestureMessage(encode(state(1, { confidence: Number.NaN }))),
    ).toThrow();
    expect(() =>
      parseGestureMessage(encode(state(1, { baselineSpan: 0 }))),
    ).toThrow(/baselineSpan/);
    expect(() =>
      parseGestureMessage(encode(release(2, 1.5))),
    ).toThrow(/power/);
  });

  it('requires booleans and non-empty reason strings', () => {
    expect(() =>
      parseGestureMessage(encode(state(1, { handPresent: 1 as never }))),
    ).toThrow(/handPresent/);
    expect(() =>
      parseGestureMessage(encode(cancel(2, ''))),
    ).toThrow(/reason/);
    expect(() =>
      parseGestureMessage(encode({ version: 1, type: 'status', seq: 1, level: 'warn', message: 'x' })),
    ).toThrow(/level/);
  });

  it('accepts partial hands, tracking coordinates, and interaction state', () => {
    const parsed = parseGestureMessage(
      encode(
        state(3, {
          gesture: 'Partial_Hand',
          handX: 0.31,
          handY: 0.82,
          fingerExtended: 2,
          shapeConfidence: 0.7,
          interaction: 'GRABBED',
        }),
      ),
    );
    expect(parsed).toMatchObject({
      gesture: 'Partial_Hand',
      handX: 0.31,
      handY: 0.82,
      fingerExtended: 2,
      shapeConfidence: 0.7,
      interaction: 'GRABBED',
    });
  });

  it('defaults tracking fields for older servers and rejects bad values', () => {
    expect(parseGestureMessage(encode(state(1)))).toMatchObject({
      handX: 0.5,
      handY: 0.5,
      fingerExtended: 0,
      shapeConfidence: 0,
      interaction: 'IDLE',
    });
    expect(() =>
      parseGestureMessage(encode(state(1, { handX: 1.4 }))),
    ).toThrow(/handX/);
    expect(() =>
      parseGestureMessage(encode(state(1, { fingerExtended: 7 }))),
    ).toThrow(/fingerExtended/);
    expect(() =>
      parseGestureMessage(
        encode(state(1, { interaction: 'PARTY' as never })),
      ),
    ).toThrow(/interaction/);
  });

  it('only accepts loopback camera preview URLs', () => {
    const withPreview = (previewUrl: unknown) =>
      parseGestureMessage(
        encode({ ...hello(), previewUrl }),
      );
    expect(
      withPreview('http://127.0.0.1:8766/preview.mjpg'),
    ).toMatchObject({ previewUrl: 'http://127.0.0.1:8766/preview.mjpg' });
    expect(withPreview(null)).toMatchObject({ previewUrl: null });
    expect(withPreview(undefined)).toMatchObject({ previewUrl: null });
    for (const bad of [
      'https://evil.example/preview.mjpg',
      'http://192.168.1.4:8766/preview.mjpg',
      'javascript:alert(1)',
      '',
    ]) {
      expect(() => withPreview(bad)).toThrow(/previewUrl/);
    }
  });

  it('reports negotiated camera settings when present', () => {
    const parsed = parseGestureMessage(
      encode({
        ...hello(),
        cameraWidth: 1280,
        cameraHeight: 720,
        cameraFps: 29.97,
      }),
    );
    expect(parsed).toMatchObject({
      cameraWidth: 1280,
      cameraHeight: 720,
      cameraFps: 29.97,
    });
  });

  it('parses optional diagnostics and defaults them for older servers', () => {
    expect(parseGestureMessage(encode(state(1)))).toMatchObject({
      calibrating: false,
      calibrationStep: '',
      depthRatio: 1.1,
      elevation: 0.5,
      lateral: 0,
      fps: 30,
      processingMs: 12,
    });

    const legacy = {
      version: 1,
      type: 'state',
      seq: 1,
      phase: 'IDLE',
      handPresent: false,
      gesture: null,
      confidence: 0,
      power: 0,
      steeringX: 0,
      steeringY: 0,
      calibrated: false,
      baselineSpan: null,
      centered: false,
      calibrationMessage: 'Show an open palm',
    };
    expect(parseGestureMessage(encode(legacy))).toMatchObject({
      calibrating: false,
      calibrationStep: '',
      depthRatio: 1,
      elevation: 0,
      lateral: 0,
      fps: 0,
      processingMs: 0,
    });
  });

  it('validates optional diagnostic ranges and types', () => {
    expect(() => parseGestureMessage(encode(state(1, { fps: 300 })))).toThrow(
      /fps/,
    );
    expect(() =>
      parseGestureMessage(encode(state(1, { processingMs: -1 }))),
    ).toThrow(/processingMs/);
    expect(() =>
      parseGestureMessage(encode(state(1, { depthRatio: 5 }))),
    ).toThrow(/depthRatio/);
    expect(() =>
      parseGestureMessage(encode(state(1, { elevation: -0.1 }))),
    ).toThrow(/elevation/);
    expect(() => parseGestureMessage(encode(state(1, { lateral: 2 })))).toThrow(
      /lateral/,
    );
    expect(() =>
      parseGestureMessage(encode(state(1, { calibrating: 1 as never }))),
    ).toThrow(/calibrating/);
    expect(() =>
      parseGestureMessage(encode(state(1, { calibrationStep: 3 as never }))),
    ).toThrow(/calibrationStep/);
  });

  it('rejects malformed JSON, non-objects, and oversized messages', () => {
    for (const raw of ['not json', '[]', 'null', '"hello"', '{']) {
      expect(() => parseGestureMessage(raw)).toThrow(GestureProtocolError);
    }
    const oversized = 'x'.repeat(MAX_GESTURE_MESSAGE_LENGTH + 1);
    expect(() => parseGestureMessage(oversized)).toThrow(/large/);
  });

  it('builds the only browser commands with the current version', () => {
    expect(JSON.parse(buildGestureResetMessage())).toEqual({
      version: 1,
      type: 'reset',
    });
    expect(JSON.parse(buildGestureCalibrateMessage())).toEqual({
      version: 1,
      type: 'calibrate',
    });
  });
});
