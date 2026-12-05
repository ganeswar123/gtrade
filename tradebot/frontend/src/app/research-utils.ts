export function parsePeriods(text: string): number[] {
  const parts = text.split(',').map(part => part.trim());
  if (parts.length < 1 || parts.length > 50 || parts.some(part => !/^\d+$/.test(part))) {
    throw new Error('Enter up to 50 comma-separated positive periods.');
  }
  const values = [...new Set(parts.map(Number))];
  if (values.some(value => !Number.isSafeInteger(value) || value < 1 || value > 500)) {
    throw new Error('Periods must be whole numbers from 1 to 500.');
  }
  return values;
}

export function equityPolyline(points: ReadonlyArray<{ value: number }>): string {
  if (points.length < 2 || points.some(point => !Number.isFinite(point.value))) return '';
  const values = points.map(point => point.value);
  const min = values.reduce((lowest, value) => Math.min(lowest, value), Infinity);
  const max = values.reduce((highest, value) => Math.max(highest, value), -Infinity);
  const range = max - min || 1;
  const indices = new Set<number>([0, values.length - 1]);
  const step = values.length > 2000 ? Math.ceil(values.length / 1000) : 1;
  for (let start = 0; start < values.length; start += step) {
    let low = start, high = start;
    for (let index = start; index < Math.min(start + step, values.length); index++) {
      if (values[index] < values[low]) low = index;
      if (values[index] > values[high]) high = index;
    }
    indices.add(low);
    indices.add(high);
  }
  return [...indices].sort((left, right) => left - right).map(index =>
    `${(index / (values.length - 1) * 960 + 20).toFixed(2)},${(180 - (values[index] - min) / range * 150).toFixed(2)}`
  ).join(' ');
}
