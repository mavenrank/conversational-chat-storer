/**
 * The UI is drawn with `zoom: 1.3` on <html> (index.css). Media queries keep
 * measuring the real viewport, so a breakpoint meant as "N px of app layout"
 * has to be multiplied by this to switch where 130% browser zoom would.
 */
export const UI_SCALE = 1.3;

export function scaledPx(px: number) {
  return Math.round(px * UI_SCALE);
}
