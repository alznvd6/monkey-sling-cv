import type { GestureConnectionStatus } from '../input/GestureInputClient';
import type { GestureAdapterTelemetry } from '../input/GestureInputAdapter';
import type {
  GestureHelloMessage,
  GestureServerMessage,
} from '../input/gestureProtocol';
import type { InputMode } from '../input/InputModeManager';
import { CV_AIM_TUNING } from '../gameplay/CVAimConfig';
import { pitchDegForSteering } from '../input/gestureMapping';

export interface InputModePanelOptions {
  onModeChange: (mode: InputMode) => void;
  onRecalibrate: () => void;
  onCalibrate: () => void;
  /** `?cvDebug=1` reveals raw depth/elevation/lateral and timing values. */
  debug?: boolean;
}

const STEP_LABELS: Record<string, string> = {
  NEUTRAL: 'Neutral hold',
  DEPTH: 'Depth: away',
  VERTICAL: 'Vertical: low/high',
  LATERAL: 'Lateral: left/right',
};

const CONNECTION_LABELS: Record<GestureConnectionStatus, string> = {
  idle: 'Off',
  connecting: 'Connecting…',
  connected: 'Connected',
  disconnected: 'Not running',
  error: 'Connection error',
  'protocol-error': 'Protocol error',
};

const GESTURE_LABELS: Record<string, string> = {
  Open_Palm: 'OPEN',
  Closed_Fist: 'FIST',
  Partial_Hand: 'PARTIAL',
};

/**
 * Compact CV controls, live camera preview, and telemetry.
 *
 * The preview is the service's MJPEG stream, so what the player sees is the
 * exact mirrored frame the recognizer processed, with its landmarks and
 * telemetry drawn on by the Python side.
 */
export class InputModePanel {
  private readonly root: HTMLElement;
  private readonly onModeChange: (mode: InputMode) => void;
  private readonly onRecalibrate: () => void;
  private readonly onCalibrate: () => void;
  private readonly debugEnabled: boolean;
  private readonly buttons = new Map<InputMode, HTMLButtonElement>();
  private readonly statusText: HTMLElement;
  private readonly connection: HTMLElement;
  private readonly phase: HTMLElement;
  private readonly hand: HTMLElement;
  private readonly position: HTMLElement;
  private readonly calibrationRow: HTMLElement;
  private readonly calibrationValue: HTMLElement;
  private readonly powerFill: HTMLElement;
  private readonly powerLabel: HTMLElement;
  private readonly pitchFill: HTMLElement;
  private readonly pitchLabel: HTMLElement;
  private readonly aimDot: HTMLElement;
  private readonly aimLabel: HTMLElement;
  private readonly hint: HTMLElement;
  private readonly recalibrate: HTMLButtonElement;
  private readonly calibrate: HTMLButtonElement;
  private readonly debug: HTMLElement;
  private readonly error: HTMLElement;
  private readonly preview: HTMLElement;
  private readonly previewImg: HTMLImageElement;
  private readonly previewEmpty: HTMLElement;
  private readonly previewBadge: HTMLElement;
  private readonly previewOpen: HTMLAnchorElement;

  private mode: InputMode = 'pointer';
  private connectionStatus: GestureConnectionStatus = 'idle';
  private previewUrl: string | null = null;

  constructor(container: HTMLElement, options: InputModePanelOptions) {
    this.onModeChange = options.onModeChange;
    this.onRecalibrate = options.onRecalibrate;
    this.onCalibrate = options.onCalibrate;
    this.debugEnabled = options.debug ?? false;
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
      <figure class="cv-panel__preview" data-cv-preview hidden>
        <img class="cv-panel__preview-img" data-cv-preview-img alt="Live camera preview with detected hand landmarks" />
        <figcaption class="cv-panel__preview-empty" data-cv-preview-empty>
          Start the gesture service to see the camera.
        </figcaption>
        <span class="cv-panel__preview-badge" data-cv-preview-badge>NO HAND</span>
        <a class="cv-panel__preview-open" data-cv-preview-open href="#" target="_blank" rel="noreferrer" hidden>
          Full size ↗
        </a>
      </figure>
      <p class="cv-panel__status" data-cv-status>Mouse / touch is active.</p>
      <dl class="cv-panel__telemetry" data-cv-telemetry>
        <div><dt>Phase</dt><dd data-cv-phase>—</dd></div>
        <div><dt>Hand</dt><dd data-cv-hand>—</dd></div>
        <div><dt>Track</dt><dd data-cv-position>—</dd></div>
        <div data-cv-calibration-row hidden>
          <dt>Calibration</dt><dd data-cv-calibration>—</dd>
        </div>
      </dl>
      <div class="cv-panel__meter">
        <span class="cv-panel__meter-label">Power</span>
        <span class="cv-panel__meter-track">
          <span class="cv-panel__meter-fill" data-cv-power></span>
        </span>
        <span class="cv-panel__meter-value" data-cv-power-label>0%</span>
      </div>
      <div class="cv-panel__meter">
        <span class="cv-panel__meter-label">Pitch</span>
        <span class="cv-panel__meter-track">
          <span class="cv-panel__meter-fill cv-panel__meter-fill--pitch" data-cv-pitch></span>
        </span>
        <span class="cv-panel__meter-value" data-cv-pitch-label>—</span>
      </div>
      <div class="cv-panel__aim">
        <span class="cv-panel__aim-track"><span class="cv-panel__aim-dot" data-cv-aim></span></span>
        <span class="cv-panel__aim-label" data-cv-aim-label>Centre</span>
      </div>
      <p class="cv-panel__hint" data-cv-hint>
        Close a fist anywhere in view to grab the coconut.
      </p>
      <div class="cv-panel__buttons">
        <button type="button" class="cv-panel__recalibrate" data-cv-recalibrate disabled>
          Recalibrate
        </button>
        <button type="button" class="cv-panel__calibrate" data-cv-calibrate disabled>
          Calibrate 3-axis
        </button>
      </div>
      <pre class="cv-panel__debug" data-cv-debug hidden></pre>
      <p class="cv-panel__error" data-cv-error hidden></p>
    `;
    container.append(this.root);

    const statusText = this.root.querySelector<HTMLElement>('[data-cv-status]');
    const connection = this.root.querySelector<HTMLElement>('[data-cv-connection]');
    const phase = this.root.querySelector<HTMLElement>('[data-cv-phase]');
    const hand = this.root.querySelector<HTMLElement>('[data-cv-hand]');
    const position = this.root.querySelector<HTMLElement>('[data-cv-position]');
    const calibrationRow =
      this.root.querySelector<HTMLElement>('[data-cv-calibration-row]');
    const calibrationValue =
      this.root.querySelector<HTMLElement>('[data-cv-calibration]');
    const powerFill = this.root.querySelector<HTMLElement>('[data-cv-power]');
    const powerLabel = this.root.querySelector<HTMLElement>('[data-cv-power-label]');
    const pitchFill = this.root.querySelector<HTMLElement>('[data-cv-pitch]');
    const pitchLabel =
      this.root.querySelector<HTMLElement>('[data-cv-pitch-label]');
    const aimDot = this.root.querySelector<HTMLElement>('[data-cv-aim]');
    const aimLabel = this.root.querySelector<HTMLElement>('[data-cv-aim-label]');
    const hint = this.root.querySelector<HTMLElement>('[data-cv-hint]');
    const recalibrate = this.root.querySelector<HTMLButtonElement>('[data-cv-recalibrate]');
    const calibrate = this.root.querySelector<HTMLButtonElement>('[data-cv-calibrate]');
    const debug = this.root.querySelector<HTMLElement>('[data-cv-debug]');
    const error = this.root.querySelector<HTMLElement>('[data-cv-error]');
    const preview = this.root.querySelector<HTMLElement>('[data-cv-preview]');
    const previewImg =
      this.root.querySelector<HTMLImageElement>('[data-cv-preview-img]');
    const previewEmpty =
      this.root.querySelector<HTMLElement>('[data-cv-preview-empty]');
    const previewBadge =
      this.root.querySelector<HTMLElement>('[data-cv-preview-badge]');
    const previewOpen =
      this.root.querySelector<HTMLAnchorElement>('[data-cv-preview-open]');
    if (
      !statusText ||
      !connection ||
      !phase ||
      !hand ||
      !position ||
      !calibrationRow ||
      !calibrationValue ||
      !powerFill ||
      !powerLabel ||
      !pitchFill ||
      !pitchLabel ||
      !aimDot ||
      !aimLabel ||
      !hint ||
      !recalibrate ||
      !calibrate ||
      !debug ||
      !error ||
      !preview ||
      !previewImg ||
      !previewEmpty ||
      !previewBadge ||
      !previewOpen
    ) {
      throw new Error('Input mode panel elements were not created.');
    }
    this.statusText = statusText;
    this.connection = connection;
    this.phase = phase;
    this.hand = hand;
    this.position = position;
    this.calibrationRow = calibrationRow;
    this.calibrationValue = calibrationValue;
    this.powerFill = powerFill;
    this.powerLabel = powerLabel;
    this.pitchFill = pitchFill;
    this.pitchLabel = pitchLabel;
    this.aimDot = aimDot;
    this.aimLabel = aimLabel;
    this.hint = hint;
    this.recalibrate = recalibrate;
    this.calibrate = calibrate;
    this.debug = debug;
    this.error = error;
    this.preview = preview;
    this.previewImg = previewImg;
    this.previewEmpty = previewEmpty;
    this.previewBadge = previewBadge;
    this.previewOpen = previewOpen;

    this.previewImg.addEventListener('error', this.handlePreviewError);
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
    this.debug.hidden = mode !== 'gesture' || !this.debugEnabled;
    this.updateButtons();
    this.syncPreview();
    if (mode === 'pointer') {
      this.statusText.textContent = 'Mouse / touch is active.';
      this.hint.textContent = 'Drag the loaded coconut with the pointer.';
      this.setError(null);
      return;
    }
    this.statusText.textContent = this.connectionStatus === 'connected'
      ? 'Hand gesture control is active.'
      : 'Start the Python service to enable hand control.';
    this.hint.textContent =
      'Close a fist anywhere in view to grab; push away for power; open to throw.';
  }

  setConnection(status: GestureConnectionStatus): void {
    this.connectionStatus = status;
    this.root.dataset.cvConnection = status;
    this.connection.textContent = CONNECTION_LABELS[status];
    this.connection.dataset.state = status;
    this.updateButtons();
    this.syncPreview();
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
    const resolution = hello.cameraWidth && hello.cameraHeight
      ? ` ${hello.cameraWidth}×${hello.cameraHeight}`
      : '';
    const fps = hello.cameraFps ? ` @${Math.round(hello.cameraFps)}` : '';
    this.connection.textContent = `Camera ${hello.cameraIndex}${resolution}${fps}`;
    // A restarted service announces the same URL, so clear the <img> first:
    // otherwise the browser keeps a dead MJPEG request and the preview never
    // comes back without toggling input mode.
    this.stopStream();
    this.previewUrl = hello.previewUrl ?? null;
    this.syncPreview();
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

    const gestureLabel = telemetry.handPresent
      ? (GESTURE_LABELS[telemetry.gesture ?? ''] ?? 'UNKNOWN')
      : 'NO HAND';
    this.hand.textContent = telemetry.handPresent
      ? `${gestureLabel} · ${Math.round(telemetry.confidence * 100)}% · ${telemetry.fingerExtended}/4`
      : 'No hand';
    this.position.textContent = telemetry.handPresent
      ? `${telemetry.handX.toFixed(2)}, ${telemetry.handY.toFixed(2)} · d ${telemetry.depthRatio.toFixed(2)}`
      : '—';

    const interaction = telemetry.interaction;
    const stateLabel = interaction === 'READY_TO_RELEASE'
      ? 'READY TO RELEASE'
      : interaction === 'GRABBED'
        ? 'GRABBED'
        : telemetry.phase === 'RELEASE'
          ? 'RELEASED'
          : 'IDLE';
    this.previewBadge.textContent = `${gestureLabel} · ${stateLabel}`;
    this.previewBadge.dataset.interaction = interaction;
    // The streamed overlay already reports a missing hand; keep the video
    // itself unobstructed so the player can see why detection failed.

    const power = Math.min(1, Math.max(0, telemetry.power));
    this.powerFill.style.transform = `scaleX(${power})`;
    this.powerLabel.textContent = `${Math.round(power * 100)}%`;

    const pulling = telemetry.phase === 'PULLING' || telemetry.active;
    const pitchSteer = pulling
      ? Math.min(1, Math.max(-1, telemetry.steeringY))
      : 0;
    // Same helper as the launch: the displayed angle is the real one.
    const pitchDeg = pitchDegForSteering(pitchSteer);
    const pitchSpan = CV_AIM_TUNING.pitchMaxDeg - CV_AIM_TUNING.pitchMinDeg;
    const pitchFill = (pitchDeg - CV_AIM_TUNING.pitchMinDeg) / pitchSpan;
    this.pitchFill.style.transform = `scaleX(${pulling ? pitchFill : 0})`;
    this.pitchLabel.textContent = pulling ? `${Math.round(pitchDeg)}°` : '—';

    const steering = Math.min(1, Math.max(-1, telemetry.steeringX));
    this.aimDot.style.left = `${50 + steering * 44}%`;
    if (Math.abs(steering) <= 0.08) {
      this.aimLabel.textContent = 'Centre';
    } else {
      const side = steering < 0 ? 'Left' : 'Right';
      const yawDeg = Math.round(Math.abs(steering) * CV_AIM_TUNING.yawMaxDeg);
      this.aimLabel.textContent = `${side} ${yawDeg}°`;
    }

    if (telemetry.calibrating) {
      this.calibrationRow.hidden = false;
      const step = telemetry.calibrationStep;
      this.calibrationValue.textContent = step
        ? (STEP_LABELS[step] ?? step)
        : 'Arm the pull';
    } else {
      this.calibrationRow.hidden = true;
    }

    if (this.debugEnabled && this.mode === 'gesture') {
      const baseline = telemetry.baselineSpan === null
        ? '—'
        : `${telemetry.baselineSpan.toFixed(1)}px`;
      this.debug.textContent = [
        `phase ${telemetry.phase} interaction ${telemetry.interaction}`,
        `hand x ${telemetry.handX.toFixed(3)} y ${telemetry.handY.toFixed(3)} fingers ${telemetry.fingerExtended}`,
        `depthRatio ${telemetry.depthRatio.toFixed(3)}`,
        `elevation ${telemetry.elevation.toFixed(3)} lateral ${telemetry.lateral.toFixed(3)}`,
        `power ${telemetry.power.toFixed(3)} yaw ${telemetry.steeringX.toFixed(3)} pitch ${telemetry.steeringY.toFixed(3)}`,
        `baseline ${baseline} confidence ${telemetry.confidence.toFixed(2)}`,
        `fps ${telemetry.fps.toFixed(1)} processing ${telemetry.processingMs.toFixed(1)}ms`,
      ].join('\n');
    }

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
    this.previewImg.removeEventListener('error', this.handlePreviewError);
    this.stopStream();
    this.root.remove();
    this.buttons.clear();
  }

  private updateButtons(): void {
    const enabled = this.mode === 'gesture' && this.connectionStatus === 'connected';
    this.recalibrate.disabled = !enabled;
    this.calibrate.disabled = !enabled;
  }

  private syncPreview(): void {
    const visible = this.mode === 'gesture';
    this.preview.hidden = !visible;
    if (!visible) {
      this.stopStream();
      return;
    }
    if (this.connectionStatus !== 'connected') {
      this.stopStream();
      this.previewEmpty.hidden = false;
      this.previewEmpty.textContent = 'Waiting for the gesture service…';
      this.previewBadge.textContent = 'NO CAMERA';
      return;
    }
    if (!this.previewUrl) {
      this.stopStream();
      this.previewEmpty.hidden = false;
      this.previewEmpty.textContent =
        'No live preview - restart gesture_service.py to enable it.';
      this.previewBadge.textContent = 'NO CAMERA';
      return;
    }
    this.previewEmpty.hidden = true;
    this.previewOpen.hidden = false;
    this.previewOpen.href = this.previewUrl;
    if (this.previewImg.dataset.previewSrc !== this.previewUrl) {
      this.previewImg.dataset.previewSrc = this.previewUrl;
      this.previewImg.src = this.previewUrl;
    }
  }

  private stopStream(): void {
    this.previewOpen.hidden = true;
    if (this.previewImg.hasAttribute('src')) {
      this.previewImg.removeAttribute('src');
      delete this.previewImg.dataset.previewSrc;
    }
  }

  private readonly handlePreviewError = (): void => {
    if (this.mode !== 'gesture') {
      return;
    }
    this.previewEmpty.hidden = false;
    this.previewEmpty.textContent = 'Camera preview unavailable.';
    this.previewBadge.textContent = 'NO CAMERA';
  };

  private readonly handleClick = (event: Event): void => {
    const target = event.target;
    if (!(target instanceof Element)) {
      return;
    }
    if (target.closest('[data-cv-calibrate]')) {
      if (!this.calibrate.disabled) {
        this.onCalibrate();
      }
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
