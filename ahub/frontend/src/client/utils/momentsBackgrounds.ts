export const MOMENTS_BACKGROUND_STORAGE_KEY = "ahub_moments_background";

export const MOMENTS_BACKGROUNDS = [
  "/moments-backgrounds/1077105.jpg",
  "/moments-backgrounds/1078423.jpg",
  "/moments-backgrounds/1078425.jpg",
  "/moments-backgrounds/1210708.jpg",
  "/moments-backgrounds/1520656.jpg",
  "/moments-backgrounds/1520657.jpg",
  "/moments-backgrounds/1540475.jpg",
  "/moments-backgrounds/2621444.jpg",
  "/moments-backgrounds/2621446.jpg",
  "/moments-backgrounds/2621450.jpg",
  "/moments-backgrounds/2621475.jpg",
  "/moments-backgrounds/2621535.jpg",
  "/moments-backgrounds/2621548.jpg",
  "/moments-backgrounds/2621550.jpg",
  "/moments-backgrounds/2621557.jpg",
  "/moments-backgrounds/2621578.jpg",
  "/moments-backgrounds/3876048.jpg",
  "/moments-backgrounds/434615.jpg",
  "/moments-backgrounds/5225822.jpg",
  "/moments-backgrounds/5225830.jpg",
  "/moments-backgrounds/52427.jpg",
  "/moments-backgrounds/6142455.jpg",
  "/moments-backgrounds/639663.jpg",
  "/moments-backgrounds/639686.png",
  "/moments-backgrounds/642880.jpg",
  "/moments-backgrounds/642908.jpg",
  "/moments-backgrounds/642916.jpg",
  "/moments-backgrounds/647870.png",
  "/moments-backgrounds/647874.png",
  "/moments-backgrounds/647904.jpg",
  "/moments-backgrounds/6602100.jpg",
  "/moments-backgrounds/706131.jpg",
  "/moments-backgrounds/706183.jpg",
  "/moments-backgrounds/734497.jpg",
  "/moments-backgrounds/734502.jpg",
  "/moments-backgrounds/734506.jpg",
  "/moments-backgrounds/754272.jpg",
  "/moments-backgrounds/754903.jpg",
  "/moments-backgrounds/7614045.jpg",
  "/moments-backgrounds/799655.jpg",
  "/moments-backgrounds/819259.jpg",
  "/moments-backgrounds/819263.jpg",
  "/moments-backgrounds/819274.jpg",
  "/moments-backgrounds/819284.jpg",
  "/moments-backgrounds/921485.jpg",
];

let dynamicBackgrounds = [...MOMENTS_BACKGROUNDS];

if (typeof window !== "undefined") {
  fetch("/api/presets/moments-backgrounds")
    .then((r) => r.ok ? r.json() : null)
    .then((data) => {
      if (data && Array.isArray(data.backgrounds) && data.backgrounds.length > 0) {
        dynamicBackgrounds = data.backgrounds;
      }
    })
    .catch(() => {});
}

export function getStoredMomentsBackground() {
  if (typeof window === "undefined") return pickRandomMomentsBackground();

  const stored = window.localStorage.getItem(MOMENTS_BACKGROUND_STORAGE_KEY);
  if (stored && dynamicBackgrounds.includes(stored)) return stored;

  const next = pickRandomMomentsBackground();
  window.localStorage.setItem(MOMENTS_BACKGROUND_STORAGE_KEY, next);
  return next;
}

export function pickRandomMomentsBackground(current?: string) {
  if (dynamicBackgrounds.length <= 1) return dynamicBackgrounds[0] || "";

  let next = current;
  while (!next || next === current) {
    next = dynamicBackgrounds[Math.floor(Math.random() * dynamicBackgrounds.length)];
  }
  return next;
}

export function storeMomentsBackground(background: string) {
  if (typeof window === "undefined" || !background) return;
  window.localStorage.setItem(MOMENTS_BACKGROUND_STORAGE_KEY, background);
}

