// Small token-driven UI kit shared by every page. No raw colours here: everything resolves
// through the theme tokens (see theme/themes.css).
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, Info, Loader2, X, XCircle } from "lucide-react";

export const cx = (...parts) => parts.filter(Boolean).join(" ");

export function Card({ as: Tag = "section", className, children, hover = false, ...rest }) {
  return (
    <Tag className={cx("card", hover && "card-hover", className)} {...rest}>
      {children}
    </Tag>
  );
}

export function CardHeader({ title, subtitle, icon: Icon, actions, className }) {
  return (
    <div className={cx("flex flex-wrap items-start justify-between gap-2", className)}>
      <div className="flex min-w-0 items-center gap-2.5">
        {Icon && (
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-primary/12 text-primary">
            <Icon className="h-4 w-4" />
          </span>
        )}
        <div className="min-w-0">
          <h3 className="truncate text-sm text-fg">{title}</h3>
          {subtitle && <p className="text-xs text-muted">{subtitle}</p>}
        </div>
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export function PageHeader({ title, description, actions, icon: Icon }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="flex min-w-0 items-center gap-3">
        {Icon && (
          <span className="hidden h-10 w-10 items-center justify-center rounded-lg bg-primary/12 text-primary sm:flex">
            <Icon className="h-5 w-5" />
          </span>
        )}
        <div className="min-w-0">
          <h2 className="text-xl text-fg sm:text-2xl">{title}</h2>
          {description && <p className="mt-0.5 text-sm text-muted">{description}</p>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Badge({ tone = "neutral", icon: Icon, children, className, ...rest }) {
  return (
    <span className={cx("badge", `badge-${tone}`, className)} {...rest}>
      {Icon && <Icon className="h-3 w-3" aria-hidden="true" />}
      {children}
    </span>
  );
}

export function Skeleton({ className }) {
  return <div className={cx("skeleton", className)} aria-hidden="true" />;
}

export function LoadingBlock({ label = "Loading…", lines = 3 }) {
  return (
    <div role="status" aria-label={label} className="space-y-2">
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className={cx("h-4", i === lines - 1 ? "w-2/3" : "w-full")} />
      ))}
      <span className="sr-only">{label}</span>
    </div>
  );
}

export function Spinner({ className }) {
  return <Loader2 className={cx("h-4 w-4 animate-spin", className)} aria-hidden="true" />;
}

export function EmptyState({ icon: Icon = Info, title, children, action, className }) {
  return (
    <div className={cx("flex flex-col items-center justify-center rounded-lg border border-dashed border-line-strong px-6 py-10 text-center", className)}>
      <span className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-primary/10 text-primary">
        <Icon className="h-6 w-6" aria-hidden="true" />
      </span>
      <p className="text-sm font-medium text-fg">{title}</p>
      {children && <div className="mt-1 max-w-md text-sm text-muted">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorState({ message, onRetry, className }) {
  return (
    <div role="alert" className={cx("flex items-center justify-between gap-3 rounded-md border border-danger/30 bg-danger/10 px-4 py-3 text-sm text-danger", className)}>
      <span className="flex items-center gap-2">
        <XCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
        {message}
      </span>
      {onRetry && (
        <button type="button" onClick={onRetry} className="font-medium underline">
          Retry
        </button>
      )}
    </div>
  );
}

export function Notice({ tone = "info", children, className }) {
  const Icon = { info: Info, warning: AlertTriangle, success: CheckCircle2 }[tone] || Info;
  return (
    <div className={cx("flex items-start gap-2 rounded-md border px-3 py-2 text-xs", className)}
      style={{ color: `var(--${tone})`, background: `color-mix(in oklab, var(--${tone}) 10%, transparent)`, borderColor: `color-mix(in oklab, var(--${tone}) 30%, transparent)` }}>
      <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <div>{children}</div>
    </div>
  );
}

export function Tooltip({ text, children }) {
  return (
    <span className="tip inline-flex" data-tip={text}>
      {children}
    </span>
  );
}

/** Segmented control / tab strip. `variant="tabs"` gives the editor-tab look. */
export function Segmented({ value, onChange, options, label, className }) {
  return (
    <div role="tablist" aria-label={label} className={cx("inline-flex rounded-md border border-line bg-sunken p-0.5", className)}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="tab"
          aria-selected={value === o.value}
          onClick={() => onChange(o.value)}
          className={cx(
            "rounded-[calc(var(--radius-md)-2px)] px-3 py-1 text-xs font-medium transition",
            value === o.value ? "bg-primary/15 text-fg ring-1 ring-primary/50" : "text-muted hover:text-fg"
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function KpiCard({ label, value, hint, icon: Icon, tone = "primary", loading }) {
  return (
    <Card className="card-hover p-4" data-testid={`kpi-${label.toLowerCase().replace(/\s+/g, "-")}`}>
      <div className="flex items-start justify-between gap-2">
        <p className="label-font text-xs font-medium uppercase tracking-wide text-muted">{label}</p>
        {Icon && (
          <span className="flex h-8 w-8 items-center justify-center rounded-md" style={{ color: `var(--${tone})`, background: `color-mix(in oklab, var(--${tone}) 14%, transparent)` }}>
            <Icon className="h-4 w-4" aria-hidden="true" />
          </span>
        )}
      </div>
      {loading ? (
        <Skeleton className="mt-3 h-8 w-20" />
      ) : (
        <p className="tabular mt-2 text-3xl font-semibold text-fg" data-testid="kpi-value">{value}</p>
      )}
      {hint && <p className="mt-1 text-xs text-muted">{hint}</p>}
    </Card>
  );
}

// ------------------------------------------------------------------ modal / drawer
export function Modal({ open, onClose, title, children, wide = false, side = false }) {
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    ref.current?.focus();
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex" role="presentation">
      <div className="scrim absolute inset-0" onClick={onClose} data-testid="modal-scrim" />
      <div
        ref={ref}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={cx(
          "relative m-auto flex max-h-[90vh] w-[calc(100%-2rem)] flex-col border border-line-strong shadow-[var(--shadow-lg)] outline-none",
          side ? "ml-auto mr-0 h-full max-h-none rounded-none sm:w-[26rem]" : "pop-in rounded-lg",
          wide && !side ? "max-w-2xl" : !side && "max-w-md"
        )}
        style={{ background: "var(--modal-bg)", backdropFilter: "var(--card-backdrop)", animation: side ? "slideInRight calc(var(--dur) * 1.6) ease-out both" : undefined }}
      >
        <div className="flex items-center justify-between border-b border-line px-5 py-3">
          <h3 className="text-sm text-fg">{title}</h3>
          <button type="button" onClick={onClose} aria-label="Close" className="btn btn-ghost btn-sm !px-1.5">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ toasts
const ToastContext = createContext(null);
const TONE_ICON = { success: CheckCircle2, danger: XCircle, info: Info, warning: AlertTriangle };

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);
  const idRef = useRef(0);
  const dismiss = useCallback((id) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const push = useCallback((message, tone = "info") => {
    const id = ++idRef.current;
    setToasts((t) => [...t.slice(-3), { id, message, tone }]);
    setTimeout(() => dismiss(id), tone === "danger" ? 7000 : 3500);
  }, [dismiss]);
  const api = useMemo(() => ({
    success: (m) => push(m, "success"), error: (m) => push(m, "danger"), info: (m) => push(m, "info"), warning: (m) => push(m, "warning"),
  }), [push]);
  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2" aria-live="polite">
        {toasts.map((t) => {
          const Icon = TONE_ICON[t.tone];
          return (
            <div key={t.id} role="status" className="pop-in pointer-events-auto flex items-start gap-2 rounded-md border border-line-strong px-3 py-2.5 text-sm text-fg shadow-[var(--shadow-md)]"
              style={{ background: "var(--modal-bg)", borderLeft: `3px solid var(--${t.tone})` }}>
              <Icon className="mt-0.5 h-4 w-4 shrink-0" style={{ color: `var(--${t.tone})` }} aria-hidden="true" />
              <span className="flex-1">{t.message}</span>
              <button type="button" aria-label="Dismiss" onClick={() => dismiss(t.id)} className="text-muted hover:text-fg"><X className="h-3.5 w-3.5" /></button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

const NOOP_TOAST = { success() {}, error() {}, info() {}, warning() {} };
/** Safe without a provider (unit tests of single components). */
export function useToast() {
  return useContext(ToastContext) || NOOP_TOAST;
}

const STATUS_TONE = { running: "info", queued: "neutral", stopping: "warning", completed: "success", stopped: "neutral", failed: "danger" };
export function StatusPill({ status }) {
  return (
    <Badge tone={STATUS_TONE[status] || "neutral"}>
      {(status === "running" || status === "stopping") && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" aria-hidden="true" />}
      {status}
    </Badge>
  );
}
