import * as THREE from 'three';

export type ResizeHandler = (width: number, height: number) => void;

export class Renderer {
  readonly renderer: THREE.WebGLRenderer;
  readonly domElement: HTMLCanvasElement;

  private readonly container: HTMLElement;
  private readonly resizeObserver: ResizeObserver;
  private resizeHandler: ResizeHandler | null = null;

  constructor(container: HTMLElement) {
    this.container = container;

    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      powerPreference: 'high-performance',
    });
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.06;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    this.renderer.setClearColor(0xb8e9f7, 1);

    this.domElement = this.renderer.domElement;
    this.domElement.className = 'game-canvas';
    this.domElement.setAttribute('aria-hidden', 'true');
    container.append(this.domElement);

    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(container);
    this.resize();
  }

  get aspect(): number {
    const width = this.container.clientWidth;
    const height = this.container.clientHeight;
    return height > 0 ? width / height : 1;
  }

  setResizeHandler(handler: ResizeHandler | null): void {
    this.resizeHandler = handler;
  }

  render(scene: THREE.Scene, camera: THREE.Camera): void {
    this.renderer.render(scene, camera);
  }

  dispose(): void {
    this.resizeObserver.disconnect();
    this.resizeHandler = null;
    this.renderer.dispose();
    this.domElement.remove();
  }

  private resize(): void {
    const width = Math.max(1, this.container.clientWidth);
    const height = Math.max(1, this.container.clientHeight);

    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setSize(width, height);
    this.resizeHandler?.(width, height);
  }
}
