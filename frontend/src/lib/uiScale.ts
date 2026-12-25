/**
 * The UI is drawn at 130%: the root font size is 1.3x the browser default and
 * every size is in rem (index.css). Media queries keep measuring the real
 * viewport, so a breakpoint meant as "N px of app layout" has to be multiplied
 * by this to switch where 130% browser zoom would.
 */
export const UI_SCALE = 1.3;

export function scaledPx(px: number) {
  return Math.round(px * UI_SCALE);
}

/** Pixels in one rem right now (20.8 at the default scale). */
export function rootFontPx() {
  return parseFloat(getComputedStyle(document.documentElement).fontSize) || 16 * UI_SCALE;
}
