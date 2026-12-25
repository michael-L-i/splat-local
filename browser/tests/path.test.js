import test from 'node:test';
import assert from 'node:assert/strict';
import { cameraPath } from '../../viewer/path.js';

const yaw = (a) => [Math.cos(a / 2), 0, Math.sin(a / 2), 0];
const walk = Array.from({ length: 80 }, (_, i) => ({
  position: [i * 0.1, i % 2 ? 0.05 : -0.05, 0], rotation: yaw((i / 79) * Math.PI / 2),
}));

test('path runs from the first camera to the last, looking where they looked', () => {
  const path = cameraPath(walk);
  assert.ok(path.at(0).position[0] < 0.5);
  assert.ok(path.at(1).position[0] > 7.4);
  assert.ok(path.at(0).forward[2] > 0.95);
  assert.ok(path.at(1).forward[0] > 0.95);
});

test('hand shake is averaged out', () => {
  const path = cameraPath(walk);
  for (let t = 0.2; t < 0.8; t += 0.05) assert.ok(Math.abs(path.at(t).position[1]) < 0.02);
});

test('a pan in place still takes time, and nothing is ever NaN', () => {
  const still = Array.from({ length: 30 }, (_, i) => ({ position: [0, 0, 0], rotation: yaw(i / 29 * 2) }));
  const mid = cameraPath(still).at(0.5).forward;
  assert.ok(Math.abs(Math.atan2(mid[0], mid[2]) - 1) < 0.1);
  for (const cams of [walk.slice(0, 1), walk.slice(0, 2), Array(5).fill(walk[0])]) {
    for (const t of [0, 0.5, 1]) {
      const { position, forward } = cameraPath(cams).at(t);
      assert.ok([...position, ...forward].every(Number.isFinite));
    }
  }
});
