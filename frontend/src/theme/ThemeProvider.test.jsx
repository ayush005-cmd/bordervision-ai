import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { ThemeProvider, loadAppearance, useTheme } from "./ThemeProvider";
import { DEFAULT_THEME, STORAGE_KEY, THEMES } from "./themes";

const css = readFileSync(resolve(process.cwd(), "src/theme/themes.css"), "utf8");
const wrapper = ({ children }) => <ThemeProvider>{children}</ThemeProvider>;
const root = () => document.documentElement;

beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("theme registry", () => {
  it("provides the seven requested themes", () => {
    expect(THEMES.map((t) => t.id)).toEqual(["glass", "classic-dark", "colorful-dark", "vscode", "clean-light", "premium-light", "high-contrast"]);
    expect(THEMES.map((t) => t.label)).toEqual(["Glassmorphism", "Classic Dark", "Colourful Dark", "VS Code Inspired", "Clean Light", "Premium Light", "High Contrast"]);
  });

  // The tokens are the single source of colours: every theme must define the complete set.
  const REQUIRED = ["--bg", "--surface", "--card-bg", "--card-border", "--elevated", "--sunken", "--fg", "--fg2", "--muted", "--line", "--line-strong", "--primary", "--primary-fg",
    "--secondary", "--success", "--warning", "--danger", "--info", "--side-bg", "--side-fg", "--side-active-bg", "--side-active-fg", "--nav-bg", "--input-bg", "--thead-bg",
    "--modal-bg", "--scrim", "--shadow-sm", "--shadow-md", "--shadow-lg", "--radius-sm", "--radius-md", "--radius-lg", "--ov-zone", "--ov-zone-idle", "--ov-line", "--ov-draft",
    ...Array.from({ length: 8 }, (_, i) => `--chart-${i + 1}`)];
  it.each(THEMES.map((t) => t.id))("theme %s defines every required token", (id) => {
    const start = css.indexOf(`[data-theme="${id}"] {`);
    expect(start).toBeGreaterThan(-1);
    const block = css.slice(start, css.indexOf("\n}", start));
    const missing = REQUIRED.filter((t) => !new RegExp(`${t}\\s*:`).test(block));
    expect(missing).toEqual([]);
  });

  it("themes are visually distinct (no two share the same background + primary)", () => {
    const sig = THEMES.map((t) => {
      const block = css.slice(css.indexOf(`[data-theme="${t.id}"] {`));
      return `${/--bg:\s*([^;]+);/.exec(block)[1]}|${/--primary:\s*([^;]+);/.exec(block)[1]}`;
    });
    expect(new Set(sig).size).toBe(THEMES.length);
  });
});

describe("ThemeProvider", () => {
  it("applies the default theme, density and motion to <html>", () => {
    renderHook(() => useTheme(), { wrapper });
    expect(root()).toHaveAttribute("data-theme", DEFAULT_THEME);
    expect(root()).toHaveAttribute("data-density", "default");
  });

  it("switches theme at runtime and persists it", () => {
    const { result } = renderHook(() => useTheme(), { wrapper });
    act(() => result.current.setTheme("glass"));
    expect(root()).toHaveAttribute("data-theme", "glass");
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)).theme).toBe("glass");
    for (const t of THEMES) {
      act(() => result.current.setTheme(t.id));
      expect(root()).toHaveAttribute("data-theme", t.id);
      expect(result.current.themeMeta.label).toBe(t.label);
    }
  });

  it("restores the saved theme after a 'refresh' (fresh mount)", () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ theme: "vscode", density: "compact", motion: "reduced" }));
    const { result } = renderHook(() => useTheme(), { wrapper });
    expect(result.current.theme).toBe("vscode");
    expect(root()).toHaveAttribute("data-theme", "vscode");
    expect(root()).toHaveAttribute("data-density", "compact");
    expect(root()).toHaveAttribute("data-motion", "reduced");
  });

  it("ignores corrupt or unknown stored values", () => {
    localStorage.setItem(STORAGE_KEY, "{not json");
    expect(loadAppearance().theme).toBe(DEFAULT_THEME);
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ theme: "neon-pink", density: "huge", motion: 5 }));
    expect(loadAppearance()).toEqual({ theme: DEFAULT_THEME, density: "default", motion: "system" });
  });

  it("keeps working when storage is unavailable", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
    const { result } = renderHook(() => useTheme(), { wrapper });
    act(() => result.current.setTheme("clean-light"));
    expect(root()).toHaveAttribute("data-theme", "clean-light");
  });

  it("'reduced' motion sets data-motion=reduced; 'full' sets full", () => {
    const { result } = renderHook(() => useTheme(), { wrapper });
    act(() => result.current.setMotion("reduced"));
    expect(root()).toHaveAttribute("data-motion", "reduced");
    act(() => result.current.setMotion("full"));
    expect(root()).toHaveAttribute("data-motion", "full");
  });

  it("useTheme outside a provider fails loudly", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => renderHook(() => useTheme())).toThrow(/ThemeProvider/);
    spy.mockRestore();
  });
});
