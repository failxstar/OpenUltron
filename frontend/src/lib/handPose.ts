// Session-only one-class gesture model. Only a speech interruption can be learned.
export type Point = [number, number];

function features(points: Point[], aspect: number): number[] | null {
  if (points.length !== 21 || !Number.isFinite(aspect) || aspect <= 0) return null;
  const distance = (a: number, b: number) => Math.hypot(
    (points[a][0] - points[b][0]) * aspect, points[a][1] - points[b][1],
  );
  const scale = distance(0, 9) + distance(5, 17);
  if (!Number.isFinite(scale) || scale < 0.12) return null;
  // Pairwise distances remove position, mirror, size and in-plane rotation.
  const tips = [4, 8, 12, 16, 20];
  const vector = tips.flatMap((a, i) => [0, 9, ...tips.slice(i + 1)].map(b => distance(a, b) / scale));
  return vector.every(Number.isFinite) ? vector : null;
}

const rms = (v: number[], mean: number[]) =>
  Math.sqrt(v.reduce((s, x, i) => s + (x - mean[i]) ** 2, 0) / v.length);

export class StopPose {
  private center: number[] = [];
  count = 0;
  get trained() { return this.count >= 15; }

  observe(points: Point[], aspect: number) {
    if (this.trained) return;
    const v = features(points, aspect);
    if (!v) return;
    if (!this.count || rms(v, this.center) > 0.07) {
      this.center = v;
      this.count = 1;
      return;
    }
    this.count++;
    this.center = this.center.map((x, i) => x + (v[i] - x) / this.count);
  }

  matches(points: Point[], aspect: number) {
    const v = features(points, aspect);
    return this.trained && !!v && rms(v, this.center) < 0.055;
  }
}
