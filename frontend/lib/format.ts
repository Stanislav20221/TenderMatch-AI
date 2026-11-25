const unitLabels: Record<string, string> = {
  "m3/h": "м³/ч",
  m: "м",
  V: "В",
  A: "А",
  bar: "бар",
  mm: "мм",
  units: "шт.",
};

export function displayUnit(unit: string | null | undefined): string | null {
  if (!unit) return null;
  return unitLabels[unit] ?? unit;
}
