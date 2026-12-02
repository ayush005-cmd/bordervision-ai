// Theme registry. The visual tokens themselves live in themes.css; this file only holds
// metadata (name, description, layout style) so the selector and the shell can reason about them.
export const THEMES = [
  { id: "glass", label: "Glassmorphism", mode: "dark", layout: "sidebar", blurb: "Translucent layered panels with backdrop blur and depth." },
  { id: "classic-dark", label: "Classic Dark", mode: "dark", layout: "sidebar", blurb: "Restrained, neutral control-room interface." },
  { id: "colorful-dark", label: "Colourful Dark", mode: "dark", layout: "sidebar", blurb: "Dark base with vibrant accents and richer charts." },
  { id: "vscode", label: "VS Code Inspired", mode: "dark", layout: "activity", blurb: "Activity bar, compact panels, tabs and a status bar." },
  { id: "clean-light", label: "Clean Light", mode: "light", layout: "sidebar", blurb: "Enterprise white surfaces, crisp borders, subtle shadows." },
  { id: "premium-light", label: "Premium Light", mode: "light", layout: "sidebar", blurb: "Soft cards, refined serif headings, spacious layout." },
  { id: "high-contrast", label: "High Contrast", mode: "dark", layout: "sidebar", blurb: "Maximum readability: strong borders and states." },
];

export const DEFAULT_THEME = "classic-dark";
export const DENSITIES = [
  { id: "default", label: "Default" },
  { id: "compact", label: "Compact" },
  { id: "comfortable", label: "Comfortable" },
];
export const MOTIONS = [
  { id: "system", label: "Follow system" },
  { id: "full", label: "Full" },
  { id: "reduced", label: "Reduced" },
];

export const STORAGE_KEY = "bordervision.appearance.v1";
export const themeById = (id) => THEMES.find((t) => t.id === id) || THEMES.find((t) => t.id === DEFAULT_THEME);
