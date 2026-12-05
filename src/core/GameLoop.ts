export type UpdateCallback = (delta: number, elapsed: number) => void;
export type RenderCallback = (alpha: number) => void;

export const FIXED_TIMESTEP = 1 / 60;

export const MAX_FRAME_DELTA = 0.1;
export const MAX_STEPS_PER_FRAME = 8;

export class GameLoop {
  private readonly update: UpdateCallback;
  private readonly render: RenderCallback;

  private frameId: number | null = null;
  private lastTime = 0;
  private accumulator = 0;
  private elapsed = 0;

  constructor(update: UpdateCallback, render: RenderCallback) {
    this.update = update;
    this.render = render;
  }

  get isRunning(): boolean {
    return this.frameId !== null;
  }

  start(): void {
    if (this.frameId !== null) {
      return;
    }

    this.lastTime = performance.now();
    this.accumulator = 0;

    const frame = (time: number): void => {
      if (this.frameId === null) {
        return;
      }

      this.frameId = requestAnimationFrame(frame);

      // Clamp to a positive window. A timestamp that moved backwards (a
      // throttled or resumed tab) must not drain the accumulator, or the
      // fixed-step loop stops running while rendering continues.
      const elapsedSeconds = (time - this.lastTime) / 1000;
      this.lastTime = time;
      const frameDelta = elapsedSeconds > 0 ? Math.min(elapsedSeconds, MAX_FRAME_DELTA) : 0;
      this.accumulator += frameDelta;

      let steps = 0;
      while (this.accumulator >= FIXED_TIMESTEP && steps < MAX_STEPS_PER_FRAME) {
        this.update(FIXED_TIMESTEP, this.elapsed);
        this.elapsed += FIXED_TIMESTEP;
        this.accumulator -= FIXED_TIMESTEP;
        steps += 1;
      }

      this.render(this.accumulator / FIXED_TIMESTEP);
    };

    this.frameId = requestAnimationFrame(frame);
  }

  stop(): void {
    if (this.frameId !== null) {
      cancelAnimationFrame(this.frameId);
      this.frameId = null;
    }
    this.accumulator = 0;
  }
}
