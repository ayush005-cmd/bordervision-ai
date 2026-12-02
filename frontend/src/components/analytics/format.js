// Small helpers shared by the analytics components.
export const num = (v, d = 0) => (v == null || !Number.isFinite(v) ? "—" : Number(v).toLocaleString("en", { maximumFractionDigits: d }));
export const pctText = (v) => (v == null ? "—" : `${v}%`);
export const secs = (v) => (v == null ? "—" : `${num(v, 1)} s`);
export const signed = (v, d = 1) => (v == null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${num(Math.abs(v), d)}`);
export const rows = (list) => (list || []).map((r) => ({ name: r.name, value: r.count }));
