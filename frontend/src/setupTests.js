import "@testing-library/jest-dom/vitest";

// jsdom has no layout engine or ResizeObserver; charts and responsive widgets need harmless stand-ins.
if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}
