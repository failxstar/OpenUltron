import { expect, test } from 'vitest';
import { StopPose, type Point } from './handPose';

test('stop training requires stable frames and tolerates scale and mirroring', () => {
  const open: Point[] = Array.from({ length: 21 }, (_, i) => [0.1 + i * 0.02, 0.7 - (i % 5) * 0.1]);
  const closed: Point[] = open.map(([x, y], i) => i > 0 && i % 4 === 0 ? [0.3, 0.5] : [x, y]);
  const pose = new StopPose();
  for (let i = 0; i < 10; i++) pose.observe(open, 1);
  pose.observe(closed, 1);
  expect(pose.count).toBe(1);
  expect(pose.matches(open, 1)).toBe(false);
  for (let i = 0; i < 15; i++) pose.observe(open, 1);
  expect(pose.matches(open.map(([x, y]) => [1 - x * 0.75, y * 0.75]), 1)).toBe(true);
  expect(pose.matches(closed, 1)).toBe(false);
  expect(pose.matches([], 1)).toBe(false);
});
