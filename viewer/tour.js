// Fly the camera along the path the footage was filmed on.
//
// Splats are only good near the cameras that saw them, so this is both the best place to
// start and the best way to be shown around. Any deliberate input hands the camera over.
import { cameraPath } from "./path.js";

const NAV_KEY = /^(arrow(up|down|left|right)|[wasd])$/i;
const TYPING = /^(input|select|textarea|button)$/i;

export function createTour(rig, canvas) {
  const { camera, controls } = rig;
  let path = null;
  let fov = camera.fov;
  let clock = null; // seconds into the tour, or null when not touring
  let loop = false;
  let pace = 1;
  let steered = false; // the visitor has moved the camera: stop moving it for them
  let onChange = () => {};

  function viewAt(t) {
    // World space is the capture's y-down space turned half a turn about x.
    const { position: [x, y, z], forward: [fx, fy, fz] } = path.at(t);
    const reach = rig.radius * 0.5;
    if (camera.fov !== fov) {
      camera.fov = fov;
      camera.updateProjectionMatrix();
    }
    camera.position.set(x, -y, -z);
    controls.target.set(x + fx * reach, -(y + fy * reach), -(z + fz * reach));
    controls.update();
    rig.invalidate();
  }

  function stop() {
    if (clock === null) return;
    clock = null;
    onChange(false);
  }

  function takeOver() {
    steered = true;
    stop();
  }
  canvas.addEventListener("pointerdown", takeOver, { passive: true });
  canvas.addEventListener("wheel", takeOver, { passive: true });
  window.addEventListener("keydown", (e) => {
    if (NAV_KEY.test(e.key) && !TYPING.test(document.activeElement?.tagName || "")) takeOver();
  });

  rig.onFrame((dt) => {
    if (clock === null) return;
    clock += dt * pace;
    const t = clock / path.seconds;
    if (loop) viewAt(1 - Math.abs(1 - (t % 2))); // there and back again
    else {
      viewAt(Math.min(t, 1));
      if (t >= 1) stop();
    }
  });

  return {
    // cameras: cam-to-world poses in capture order, as in the job state.
    setCameras(cameras) {
      stop();
      steered = false;
      path = cameras?.length ? cameraPath(cameras) : null;
      // Same field of view as the footage: narrower magnifies the splats and looks soft.
      if (path) fov = Math.min(80, Math.max(40, cameras[0].fov || camera.fov));
    },
    // Go to the start of the path, unless the visitor is already looking around.
    showStart() { if (path && !steered) viewAt(0); },
    start(options = {}) {
      if (!path) return;
      loop = options.loop ?? false;
      pace = options.pace ?? 1;
      clock = 0;
      onChange(true);
    },
    stop,
    get touring() { return clock !== null; },
    onChange(fn) { onChange = fn; },
  };
}
