#!/bin/sh
# Regenerate the offline Three.js subset. Only maintainers updating the dependency need Node.
set -eu
cd "$(dirname "$0")/.."
tools=$(mktemp -d)
trap 'rm -rf "$tools"' EXIT
npm install --prefix "$tools" --ignore-scripts --no-audit --no-fund --no-save three@0.180.0 esbuild@0.28.2
cat > "$tools/three.js" <<'JS'
export { WebGLRenderer, Scene, PerspectiveCamera, Group, GridHelper, DirectionalLight, HemisphereLight,
  Color, Mesh, MeshStandardMaterial, MeshBasicMaterial, CylinderGeometry, RingGeometry, BoxGeometry,
  Vector3, PCFSoftShadowMap } from "three";
export { OrbitControls } from "three/addons/controls/OrbitControls.js";
export { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
JS
"$tools/node_modules/.bin/esbuild" "$tools/three.js" --format=esm --bundle --minify --supported:template-literal=false --outfile=testbed/ui/vendor/three.js
cp "$tools/node_modules/three/LICENSE" testbed/ui/vendor/three.LICENSE
