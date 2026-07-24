/** Champions League qualification zone: top-4 positions get an accent highlight. */
export function isTopZone(position: number): boolean {
  return position <= 4
}
