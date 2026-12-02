import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { DEFAULT_THEME, DENSITIES, MOTIONS, STORAGE_KEY, THEMES, themeById } from "./themes";

const ThemeContext = createContext(null);

// Storage can be unavailable (private mode, blocked cookies); the UI must still work without it.
export function loadAppearance() {
  const fallback = { theme: DEFAULT_THEME, density: "default", motion: "system" };
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    if (!raw || typeof raw !== "object") return fallback;
    return {
      theme: THEMES.some((t) => t.id === raw.theme) ? raw.theme : fallback.theme,
      density: DENSITIES.some((d) => d.id === raw.density) ? raw.density : fallback.density,
      motion: MOTIONS.some((m) => m.id === raw.motion) ? raw.motion : fallback.motion,
    };
  } catch {
    return fallback;
  }
}

function reducedMotionWanted(motion) {
  if (motion === "reduced") return true;
  if (motion === "full") return false;
  try {
    return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  } catch {
    return false;
  }
}

export function applyAppearance({ theme, density, motion }) {
  const root = document.documentElement;
  root.setAttribute("data-theme", theme);
  root.setAttribute("data-density", density);
  root.setAttribute("data-motion", reducedMotionWanted(motion) ? "reduced" : "full");
}

export function ThemeProvider({ children }) {
  const [appearance, setAppearance] = useState(loadAppearance);

  useEffect(() => {
    applyAppearance(appearance);
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(appearance));
    } catch {
      /* not persisted; still applied for this session */
    }
  }, [appearance]);

  const setTheme = useCallback((theme) => setAppearance((a) => ({ ...a, theme })), []);
  const setDensity = useCallback((density) => setAppearance((a) => ({ ...a, density })), []);
  const setMotion = useCallback((motion) => setAppearance((a) => ({ ...a, motion })), []);

  const value = useMemo(
    () => ({ ...appearance, themeMeta: themeById(appearance.theme), setTheme, setDensity, setMotion }),
    [appearance, setTheme, setDensity, setMotion]
  );
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be used inside <ThemeProvider>");
  return ctx;
}
