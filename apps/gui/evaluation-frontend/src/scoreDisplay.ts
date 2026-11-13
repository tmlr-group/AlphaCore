export function percent(value: number | null): number | 'Unknown' {
  return typeof value === 'number' && Number.isFinite(value) ? Math.round(value * 100) : 'Unknown';
}
export function seconds(value: number | null): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(1) : 'Unknown';
}
export function accuracyColor(value: number | null): string | undefined {
  return value == null ? undefined : value >= 0.8 ? '#3f8600' : '#cf1322';
}
