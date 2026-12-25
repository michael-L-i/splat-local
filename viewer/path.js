// The captured camera path, smoothed for flying along.
//
// Raw camera poses carry every step and wobble of the person filming. Averaging
// each pose with its neighbours keeps the route and drops the shake; resampling
// by distance then holds the speed steady through pauses and rushed stretches.
// server/stages/flythrough.py renders videos along the same path: keep the two alike.

const SECONDS_MIN = 6, SECONDS_MAX = 24;

// Weighted average over a window of neighbours, clamped at the ends.
export function smooth(rows, sigma) {
  const half = Math.ceil(sigma * 3);
  return rows.map((_, i) => {
    const sum = [0, 0, 0];
    let total = 0;
    for (let j = Math.max(0, i - half); j <= Math.min(rows.length - 1, i + half); j++) {
      const w = Math.exp(-((j - i) ** 2) / (2 * sigma * sigma));
      total += w;
      for (let k = 0; k < 3; k++) sum[k] += w * rows[j][k];
    }
    return sum.map((v) => v / total);
  });
}

const unit = (v) => { const n = Math.hypot(...v) || 1; return v.map((x) => x / n); };
const ease = (t) => t * t * (3 - 2 * t);

// cameras: [{ position: [x,y,z], rotation: [qw,qx,qy,qz] }], cam-to-world, capture order.
// at(t) for t in 0..1 gives { position, forward } in the same (y-down) world.
export function cameraPath(cameras) {
  const sigma = Math.max(1, cameras.length / 40);
  const positions = smooth(cameras.map((c) => c.position), sigma);
  const forwards = smooth(cameras.map(({ rotation: [w, x, y, z] }) => [
    2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y),
  ]), sigma).map(unit);

  // Progress counts turning as well as travel, or a pan in place would be a jump cut.
  const moves = positions.slice(1).map((p, i) => Math.hypot(...p.map((v, k) => v - positions[i][k])));
  const turns = forwards.slice(1).map((f, i) =>
    Math.acos(Math.min(1, Math.max(-1, f.reduce((s, v, k) => s + v * forwards[i][k], 0)))));
  const travel = moves.reduce((a, b) => a + b, 0) || 1;
  const turning = turns.reduce((a, b) => a + b, 0);
  const progress = [0];
  moves.forEach((m, i) => progress.push(progress[i] + m / travel + turns[i] / Math.PI));
  const total = progress[progress.length - 1] || 1;

  return {
    seconds: Math.min(SECONDS_MAX, Math.max(SECONDS_MIN, 6 + (turning / Math.PI) * 6)),
    at(t) {
      const want = ease(Math.min(1, Math.max(0, t))) * total;
      let i = progress.findIndex((p) => p >= want);
      if (i <= 0) i = Math.min(1, cameras.length - 1);
      const a = Math.max(0, i - 1);
      const span = progress[i] - progress[a];
      const f = span > 0 ? Math.min(1, Math.max(0, (want - progress[a]) / span)) : 0;
      const mix = (u, v) => u.map((x, k) => x + (v[k] - x) * f);
      return { position: mix(positions[a], positions[i]), forward: unit(mix(forwards[a], forwards[i])) };
    },
  };
}
