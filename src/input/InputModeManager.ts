export type InputMode = 'pointer' | 'gesture';

export type InputModeListener = (mode: InputMode, previous: InputMode) => void;

/** Tiny observable mode holder; GameApp owns the side effects of a switch. */
export class InputModeManager {
  private modeValue: InputMode;
  private readonly listeners = new Set<InputModeListener>();

  constructor(initial: InputMode = 'pointer') {
    this.modeValue = initial;
  }

  get mode(): InputMode {
    return this.modeValue;
  }

  setMode(mode: InputMode): void {
    if (mode === this.modeValue) {
      return;
    }
    const previous = this.modeValue;
    this.modeValue = mode;
    for (const listener of this.listeners) {
      listener(mode, previous);
    }
  }

  subscribe(listener: InputModeListener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  dispose(): void {
    this.listeners.clear();
  }
}
