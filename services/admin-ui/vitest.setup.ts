import "@testing-library/jest-dom/vitest";

// Node 25 defines a localStorage global of its own, which shadows jsdom's and
// has no methods unless Node is started with --localstorage-file. CI runs Node
// 22, where jsdom's works; put an in-memory one back so the suite behaves the
// same on a newer local Node.
if (typeof window !== "undefined" && typeof window.localStorage?.getItem !== "function") {
  const items = new Map<string, string>();
  const storage: Storage = {
    get length() {
      return items.size;
    },
    clear: () => items.clear(),
    getItem: (key) => items.get(key) ?? null,
    key: (index) => [...items.keys()][index] ?? null,
    removeItem: (key) => void items.delete(key),
    setItem: (key, value) => void items.set(key, String(value)),
  };
  Object.defineProperty(window, "localStorage", { configurable: true, value: storage });
}

// cmdk measures its list and scrolls the active item into view; jsdom has
// neither API.
if (typeof window !== "undefined") {
  window.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  Element.prototype.scrollIntoView ??= () => {};
}
