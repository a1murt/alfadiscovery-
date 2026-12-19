/**
 * Axis helpers shared by the demo's charts.
 */

/**
 * Ticks on round numbers.
 *
 * Dividing a range into equal parts produces ticks like 15 / 32 / 49 / 66 / 83,
 * and nobody reads a value against 49 - the axis stops carrying the values the
 * chart chose not to label directly, which is the whole job of an axis. This
 * snaps the step to 1, 2, 2.5 or 5 times a power of ten and walks whole
 * multiples of it, so the labels land on numbers a reader can interpolate
 * between.
 *
 * @param lo    low end of the data range
 * @param hi    high end of the data range
 * @param target roughly how many ticks are wanted; the result may differ by one
 *               or two, because a round step matters more than an exact count
 */
export function niceTicks(lo: number, hi: number, target: number): number[] {
  const span = hi - lo;
  if (!Number.isFinite(span) || span <= 0) return [lo];

  const rough = span / Math.max(target - 1, 1);
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const normalised = rough / magnitude;
  // The classic 1-2-5 ladder, with the breakpoints at the geometric midpoints
  // (1.5, 3, 7) rather than at the steps themselves. Rounding up at 5 instead
  // of 7 is what turned a 0-28 axis into two ticks: a rough step of 5.6 jumped
  // straight to 10, where 5 would have given six.
  const step =
    (normalised < 1.5 ? 1 : normalised < 3 ? 2 : normalised < 7 ? 5 : 10) * magnitude;

  const ticks: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) {
    // Repeated addition accumulates error: without this, a 0.1 step eventually
    // produces a tick labelled 0.30000000000000004.
    ticks.push(Number(v.toFixed(10)));
  }
  return ticks.length > 0 ? ticks : [lo, hi];
}

/**
 * How many decimals a tick list needs so no two labels render identically.
 * A 0.25-wide step printed with `toFixed(0)` gives "8, 8, 8, 9".
 */
export function tickDigits(ticks: number[]): number {
  if (ticks.length < 2) return 0;
  const step = Math.abs(ticks[1] - ticks[0]);
  if (step >= 10) return 0;
  if (step >= 1) return 0;
  if (step >= 0.1) return 1;
  return 2;
}
