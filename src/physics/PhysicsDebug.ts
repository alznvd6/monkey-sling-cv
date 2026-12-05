export interface PhysicsTestHandlers {
  launch(): void;
  reset(): void;
}

export class PhysicsTestLauncher {
  private readonly handlers: PhysicsTestHandlers;
  private attached = false;

  constructor(handlers: PhysicsTestHandlers) {
    this.handlers = handlers;
  }

  attach(): void {
    if (this.attached) {
      return;
    }
    window.addEventListener('keydown', this.onKeyDown);
    this.attached = true;
  }

  dispose(): void {
    window.removeEventListener('keydown', this.onKeyDown);
    this.attached = false;
  }

  private readonly onKeyDown = (event: KeyboardEvent): void => {
    if (event.repeat || event.ctrlKey || event.metaKey || event.altKey) {
      return;
    }
    const target = event.target as HTMLElement | null;
    if (
      target &&
      (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)
    ) {
      return;
    }

    const key = event.key.toLowerCase();
    if (key === 't') {
      event.preventDefault();
      this.handlers.launch();
    } else if (key === 'r') {
      event.preventDefault();
      this.handlers.reset();
    }
  };
}
