import type { Material, Object3D, Texture } from 'three';

type DisposableObject = Object3D & {
  geometry?: { dispose: () => void };
  material?: Material | Material[];
};

function disposeMaterial(material: Material): void {
  for (const value of Object.values(material)) {
    if (value instanceof Object && (value as Texture).isTexture) {
      (value as Texture).dispose();
    }
  }
  material.dispose();
}

export function disposeObject3D(root: Object3D): void {
  root.traverse((object) => {
    const disposable = object as DisposableObject;
    disposable.geometry?.dispose();

    if (Array.isArray(disposable.material)) {
      disposable.material.forEach(disposeMaterial);
    } else if (disposable.material) {
      disposeMaterial(disposable.material);
    }
  });
}
