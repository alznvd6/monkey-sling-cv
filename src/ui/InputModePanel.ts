import type { GestureConnectionStatus } from '../input/GestureInputClient';
import type { GestureAdapterTelemetry } from '../input/GestureInputAdapter';
import type {
  GestureHelloMessage,
  GestureServerMessage,
} from '../input/gestureProtocol';
import type { InputMode } from '../input/InputModeManager';

export interface InputModePanelOptions {
  onModeChange: (mode: InputMode) => void;
  onRecalibrate: () => void;
}

const CONNECTION_LABELS: Record<GestureConnectionStatus, string> = {
  idle: 'Off',
  connecting: 'Connecting…',
  connected: 'Connected',
  disconnected: 'Not running',
  error: 'Connection error',
  'protocol-error': 'Protocol error',
};

/** Compact CV controls + telemetry, styled to match the existing HUD. */
export class InputModePanel {
  private readonly root: HTMLElement;
  private readonly onModeChange: (mode: InputMode) => void;
  private readonly onRecalibrate: () => void;
  private readonly buttons = new Map<InputMode, HTMLButtonElement>();
  private readonly statusText: HTMLElement;
  private readonly connection: HTMLElement;
  private readonly phase: HTMLElement;
  private readonly hand: HTMLElement;
  private readonly powerFill: HTMLElement;
  private readonly powerLabel: HTMLElement;
  private readonly aimDot: HTMLElement;
  private readonly aimLabel: HTMLElement;
  private readonly hint: HTMLElement;
  private readonly recalibrate: HTMLButtonElement;
  private readonly error: HTMLElement;

  private mode: InputMode = 'pointer';
  private connectionStatus: GestureConnectionStatus = 'idle';

  constructor(container: HTMLElement, options: InputModePanelOptions) {
    this.onModeChange = options.onModeChange;
    this.onRecalibrate = options.onRecalibrate;
    this.root = document.createElement('aside');
    this.root.className = 'cv-panel';
    this.root.dataset.cvMode = 'pointer';
    this.root.setAttribute('aria-label', 'Input mode and gesture status');
    this.root.innerHTML = /* html */ `
      <div class="cv-panel__header">
        <span class="cv-panel__title">Input</span>
        <span class="cv-panel__connection" data-cv-connection>Off</span>
      </div>
      <div class="cv-panel__modes" role="group" aria-label="Input mode">
        <button type="button" class="cv-panel__mode" data-input-mode="pointer" aria-pressed="true">
          Mouse / Touch
        </button>
        <button type="button" class="cv-panel__mode" data-input-mode="gesture" aria-pressed="false">
          Hand Gesture
        </button>
      </div>
      <p class="cv-panel__status" data-cv-status>Mouse / touch is active.</p>
      <dl class="cv-panel__telemetry" data-cv-telemetry>
        <div><dt>Phase</dt><dd data-cv-phase>—</dd></div>
        <div><dt>Hand</dt><dd data-cv-hand>—</dd></div>
      </dl>
      <div class="cv-panel__meter">
        <span class="cv-panel__meter-label">Power</span>
        <span class="cv-panel__meter-track">
          <span class="cv-panel__meter-fill" data-cv-power></span>
        </span>
        <span class="cv-panel__meter-value" data-cv-power-label>0%</span>
      </div>
      <div class="cv-panel__aim">
        <span class="cv-panel__aim-track"><span class="cv-panel__aim-dot" data-cv-aim></span></span>
        <span class="cv-panel__aim-label" data-cv-aim-label>Centre</span>
      </div>
      <p class="cv-panel__hint" data-cv-hint>
        Show an open palm near the centre, then close a fist to pull.
      </p>
      <button type="button" class="cv-panel__recalibrate" data-cv-recalibrate disabled>
        Recalibrate
      </button>
      <p class="cv-panel__error" data-cv-error hidden></p>
    `;
    container.append(this.root);

    const statusText = this.root.querySelector<HTMLElement>('[data-cv-status]');
    const connection = this.root.querySelector<HTMLElement>('[data-cv-connection]');
    const phase = this.root.querySelector<HTMLElement>('[data-cv-phase]');
    const hand = this.root.querySelector<HTMLElement>('[data-cv-hand]');
    const powerFill = this.root.querySelector<HTMLElement>('[data-cv-power]');
    const powerLabel = this.root.querySelector<HTMLElement>('[data-cv-power-label]');
    const aimDot = this.root.querySelector<HTMLElement>('[data-cv-aim]');
    const aimLabel = this.root.querySelector<HTMLElement>('[data-cv-aim-label]');
    const hint = this.root.querySelector<HTMLElement>('[data-cv-hint]');
    const recalibrate = this.root.querySelector<HTMLButtonElement>('[data-cv-recalibrate]');
    const error = this.root.querySelector<HTMLElement>('[data-cv-error]');
    if (
      !statusText ||
      !connection ||
      !phase ||
      !hand ||
      !powerFill ||
      !powerLabel ||
      !aimDot ||
      !aimLabel ||
      !hint ||
      !recalibrate ||
      !error
    ) {
      throw new Error('Input mode panel elements were not created.');
    }
    this.statusText = statusText;
    this.connection = connection;
    this.phase = phase;
    this.hand = hand;
    this.powerFill = powerFill;
    this.powerLabel = powerLabel;
    this.aimDot = aimDot;
    this.aimLabel = aimLabel;
    this.hint = hint;
    this.recalibrate = recalibrate;
    this.error = error;

    this.root
      .querySelectorAll<HTMLButtonElement>('[data-input-mode]')
      .forEach((button) => {
        const mode = button.dataset.inputMode as InputMode | undefined;
        if (mode === 'pointer' || mode === 'gesture') {
          this.buttons.set(mode, button);
        }
      });
    this.root.addEventListener('click', this.handleClick);
    this.setMode('pointer');
  }

  setMode(mode: InputMode): void {
    this.mode = mode;
    this.root.dataset.cvMode = mode;
    for (const [value, button] of this.buttons) {
      const active = value === mode;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', String(active));
    }
    this.recalibrate.disabled = mode !== 'gesture' || this.connectionStatus !== 'connected';
    if (mode === 'pointer') {
      this.statusText.textContent = 'Mouse / touch is active.';
      this.hint.textContent = 'Drag the loaded coconut with the pointer.';
      this.setError(null);
      return;
    }
    this.statusText.textContent = this.connectionStatus === 'connected'
      ? 'Hand gesture control is active.'
      : 'Start the Python service to enable hand control.';
    this.hint.textContent = 'Show an open palm near the centre, then close a fist to pull.';
  }

  setConnection(status: GestureConnectionStatus): void {
    this.connectionStatus = status;
    this.root.dataset.cvConnection = status;
    this.connection.textContent = CONNECTION_LABELS[status];
    this.connection.dataset.state = status;
    this.recalibrate.disabled = this.mode !== 'gesture' || status !== 'connected';
    if (this.mode !== 'gesture') {
      return;
    }
    if (status === 'connected') {
      this.statusText.textContent = 'Hand gesture control is active.';
      this.setError(null);
    } else if (status === 'connecting') {
      this.statusText.textContent = 'Connecting to the gesture service…';
    } else if (status === 'protocol-error' || status === 'error') {
      this.statusText.textContent = 'Gesture service problem.';
    } else {
      this.statusText.textContent = 'Start the Python service to enable hand control.';
    }
  }

  setHello(hello: GestureHelloMessage): void {
    this.connection.textContent = `Camera ${hello.cameraIndex} · live`;
  }

  setTelemetry(telemetry: GestureAdapterTelemetry): void {
    const phase = telemetry.phase === 'PULLING'
      ? 'Pulling'
      : telemetry.phase === 'IDLE'
        ? 'Ready'
        : telemetry.phase === 'RELEASE'
          ? 'Released'
          : 'Waiting';
    this.phase.textContent = telemetry.suppressed ? `${phase} (paused)` : phase;
    this.hand.textContent = telemetry.handPresent
      ? `${telemetry.gesture ?? 'Hand'} · ${Math.round(telemetry.confidence * 100)}%`
      : 'No hand';
    const power = Math.min(1, Math.max(0, telemetry.power));
    this.powerFill.style.transform = `scaleX(${power})`;
    this.powerLabel.textContent = `${Math.round(power * 100)}%`;
    const steering = Math.min(1, Math.max(-1, telemetry.steeringX));
    this.aimDot.style.left = `${50 + steering * 44}%`;
    this.aimLabel.textContent =
      steering < -0.08 ? 'Left' : steering > 0.08 ? 'Right' : 'Centre';
    if (this.mode === 'gesture' && telemetry.calibrationMessage) {
      this.hint.textContent = telemetry.calibrationMessage;
    }
  }

  handleServerMessage(message: GestureServerMessage): void {
    if (message.type === 'status') {
      this.setError(message.level === 'error' ? message.message : null);
      if (message.level === 'info') {
        this.hint.textContent = message.message;
      }
    } else if (message.type === 'cancel') {
      this.hint.textContent = `Pull cancelled: ${message.reason}.`;
    } else if (message.type === 'release') {
      this.hint.textContent = `Release sent at ${Math.round(message.power * 100)}% power.`;
    }
  }

  setError(message: string | null, fatal = false): void {
    if (!message) {
      this.error.hidden = true;
      this.error.textContent = '';
      delete this.error.dataset.fatal;
      return;
    }
    this.error.hidden = false;
    this.error.textContent = message;
    this.error.dataset.fatal = String(fatal);
  }

  dispose(): void {
    this.root.removeEventListener('click', this.handleClick);
    this.root.remove();
    this.buttons.clear();
  }

  private readonly handleClick = (event: Event): void => {
    const target = event.target;
    if (!(target instanceof Element)) {
      return;
    }
    if (target.closest('[data-cv-recalibrate]')) {
      if (!this.recalibrate.disabled) {
        this.onRecalibrate();
      }
      return;
    }
    const button = target.closest<HTMLButtonElement>('[data-input-mode]');
    if (!button) {
      return;
    }
    const mode = button.dataset.inputMode;
    if (mode !== 'pointer' && mode !== 'gesture') {
      return;
    }
    if (mode === this.mode) {
      return;
    }
    this.setMode(mode);
    this.onModeChange(mode);
  };
}
