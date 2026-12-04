import { describe, expect, it, vi } from 'vitest';
import { InputModeManager } from '../../src/input/InputModeManager';

describe('InputModeManager', () => {
  it('defaults to pointer input', () => {
    expect(new InputModeManager().mode).toBe('pointer');
    expect(new InputModeManager('gesture').mode).toBe('gesture');
  });

  it('notifies every listener with the new and previous mode', () => {
    const manager = new InputModeManager();
    const first = vi.fn();
    const second = vi.fn();
    manager.subscribe(first);
    manager.subscribe(second);

    manager.setMode('gesture');

    expect(manager.mode).toBe('gesture');
    expect(first).toHaveBeenCalledWith('gesture', 'pointer');
    expect(second).toHaveBeenCalledWith('gesture', 'pointer');
  });

  it('does not emit when the mode is unchanged', () => {
    const manager = new InputModeManager();
    const listener = vi.fn();
    manager.subscribe(listener);

    manager.setMode('pointer');
    manager.setMode('gesture');
    manager.setMode('gesture');

    expect(listener).toHaveBeenCalledTimes(1);
  });

  it('stops notifying after unsubscribe and dispose', () => {
    const manager = new InputModeManager();
    const removed = vi.fn();
    const kept = vi.fn();
    const unsubscribe = manager.subscribe(removed);
    manager.subscribe(kept);

    unsubscribe();
    manager.setMode('gesture');
    expect(removed).not.toHaveBeenCalled();
    expect(kept).toHaveBeenCalledTimes(1);

    manager.dispose();
    manager.setMode('pointer');
    expect(kept).toHaveBeenCalledTimes(1);
  });
});
