import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  LayoutDashboard, Radio, Film, Camera, Bell, BarChart3, Settings, ShieldCheck, Menu, Activity, Palette, Siren, ClipboardList, Users, ScrollText, LogOut, UserCircle,
} from "lucide-react";
import { Link } from "react-router-dom";
import { ROLE_LABELS, useAuth } from "../hooks/useAuth";
import { useOverview, ACTIVE } from "../hooks/useOverview";
import { useAlerts } from "../hooks/useAlerts";
import { useHealth } from "../hooks/useHealth";
import { THEMES } from "../theme/themes";
import { useTheme } from "../theme/ThemeProvider";
import { Modal, Tooltip, cx } from "./ui";
import StatusBadge from "./StatusBadge";

export const NAV_ITEMS = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard },
  { to: "/live", label: "Live Monitoring", icon: Radio },
  { to: "/analysis", label: "Video Analysis", icon: Film },
  { to: "/cameras", label: "Cameras", icon: Camera },
  { to: "/alerts", label: "Alerts", icon: Siren, badge: "alerts" },
  { to: "/incidents", label: "Incidents", icon: ClipboardList },
  { to: "/events", label: "Events", icon: Bell },
  { to: "/analytics", label: "Analytics", icon: BarChart3 },
  { to: "/settings", label: "Settings", icon: Settings },
  { to: "/admin/users", label: "Users", icon: Users, permission: "user.manage" },
  { to: "/admin/audit", label: "Audit log", icon: ScrollText, permission: "audit.view" },
];

/** The entries the signed-in role may open (the server refuses the rest regardless). */
function useVisibleNav() {
  const { can } = useAuth();
  return NAV_ITEMS.filter((n) => !n.permission || can(n.permission));
}

function UserMenu() {
  const { user, signOut } = useAuth();
  if (!user) return null;
  return (
    <div className="flex items-center gap-2" data-testid="user-menu">
      <Link to="/account" className="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-muted hover:text-fg" title="My account">
        <UserCircle className="h-4 w-4" aria-hidden="true" />
        <span className="hidden max-w-[8rem] truncate sm:inline">{user.display_name || user.username}</span>
        <span className="badge badge-neutral" data-testid="role-badge">{ROLE_LABELS[user.role] || user.role}</span>
      </Link>
      <button type="button" className="btn btn-ghost !px-2" onClick={signOut} aria-label="Sign out" title="Sign out"><LogOut className="h-4 w-4" aria-hidden="true" /></button>
    </div>
  );
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5">
      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary/15 text-primary">
        <ShieldCheck className="h-5 w-5" aria-hidden="true" />
      </span>
      <div className="leading-tight md:max-lg:hidden">
        <div className="font-display text-sm font-semibold text-fg">BorderVision AI</div>
        <div className="text-[0.7rem] text-muted">Video analytics</div>
      </div>
    </div>
  );
}

function NavItems({ onNavigate }) {
  const active = useAlerts().summary?.active || 0;
  const items = useVisibleNav();
  return (
    <nav aria-label="Main" className="flex-1 space-y-0.5 p-3">
      {items.map(({ to, label, icon: Icon, badge }) => (
        <NavLink
          key={to}
          to={to}
          end={to === "/"}
          onClick={onNavigate}
          title={label}
          className={({ isActive }) =>
            cx(
              "group relative flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition md:max-lg:justify-center md:max-lg:px-0",
              isActive ? "text-[var(--side-active-fg)]" : "text-side-fg hover:bg-[var(--row-hover)] hover:text-fg"
            )
          }
          style={({ isActive }) => (isActive ? { background: "var(--side-active-bg)" } : undefined)}
        >
          <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span className="md:max-lg:sr-only">{label}</span>
          {badge === "alerts" && active > 0 && (
            <span className="ml-auto rounded-full bg-primary px-1.5 text-[10px] font-semibold leading-4 text-[var(--primary-fg)] md:max-lg:absolute md:max-lg:right-1 md:max-lg:top-0.5" data-testid="nav-alert-badge" aria-label={`${active} active alerts`}>{active > 99 ? "99+" : active}</span>
          )}
        </NavLink>
      ))}
    </nav>
  );
}

const Disclaimer = () => (
  <p className="border-t p-4 text-xs leading-relaxed text-muted md:max-lg:hidden" style={{ borderColor: "var(--side-border)" }}>
    Academic prototype. Not a certified security product. No facial or identity recognition is performed.
  </p>
);

export function ThemeQuickSwitch({ className }) {
  const { theme, setTheme } = useTheme();
  return (
    <label className={cx("flex items-center gap-1.5 text-xs text-muted", className)}>
      <Palette className="h-3.5 w-3.5" aria-hidden="true" />
      <span className="sr-only">Theme</span>
      <select aria-label="Theme" value={theme} onChange={(e) => setTheme(e.target.value)} className="py-1 pl-2 pr-6 text-xs">
        {THEMES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
      </select>
    </label>
  );
}

function ActiveIndicator() {
  const { analyses } = useOverview();
  const n = analyses.filter((a) => ACTIVE.has(a.status)).length;
  if (!n) return null;
  return (
    <span className="badge badge-info" role="status" data-testid="active-indicator">
      <Activity className="h-3 w-3 animate-pulse" aria-hidden="true" /> {n} analysis running
    </span>
  );
}

/** VS Code-style bottom status bar (only rendered for that theme). */
function StatusBar() {
  const { data, error } = useHealth();
  const { analyses } = useOverview();
  const { themeMeta } = useTheme();
  const running = analyses.filter((a) => ACTIVE.has(a.status)).length;
  return (
    <footer className="label-font flex items-center gap-4 px-3 py-0.5 text-[0.72rem]" style={{ background: "var(--status-bg)", color: "var(--status-fg)" }} data-testid="status-bar">
      <span>{error ? "● backend offline" : data?.status === "ok" ? "● backend ok" : "○ checking"}</span>
      <span>{data?.model_present === false ? "model missing" : "model ready"}</span>
      <span>{running} running</span>
      <span className="ml-auto">{themeMeta.label}</span>
      <span>v{data?.version || "—"}</span>
    </footer>
  );
}

export default function Layout() {
  const { themeMeta } = useTheme();
  const [drawer, setDrawer] = useState(false);
  const location = useLocation();
  useEffect(() => setDrawer(false), [location.pathname]);
  const activity = themeMeta.layout === "activity";
  const activeAlerts = useAlerts().summary?.active || 0;
  const navItems = useVisibleNav();
  const current = [...NAV_ITEMS, { to: "/account", label: "My account", icon: UserCircle }].find((n) => (n.to === "/" ? location.pathname === "/" : location.pathname.startsWith(n.to)));

  return (
    <div className={cx("flex min-h-screen flex-col", activity && "h-screen")} data-layout={themeMeta.layout}>
      <div className="flex min-h-0 flex-1">
        {/* desktop sidebar (or VS Code activity bar + explorer) */}
        {activity ? (
          <>
            <div className="hidden w-12 shrink-0 flex-col items-center gap-1 py-2 md:flex" style={{ background: "var(--activity-bg)" }} data-testid="activity-bar">
              <ShieldCheck className="mb-2 h-5 w-5 text-primary" aria-hidden="true" />
              {navItems.map(({ to, label, icon: Icon, badge }) => (
                <Tooltip key={to} text={label}>
                  <NavLink to={to} end={to === "/"} aria-label={label}
                    className={({ isActive }) => cx("relative flex h-10 w-10 items-center justify-center border-l-2 transition", isActive ? "border-white text-white" : "border-transparent hover:text-white")}
                    style={({ isActive }) => ({ color: isActive ? "var(--activity-active)" : "var(--activity-fg)" })}>
                    <Icon className="h-[1.15rem] w-[1.15rem]" aria-hidden="true" />
                    {badge === "alerts" && activeAlerts > 0 && <span className="absolute right-0.5 top-0.5 rounded-full bg-primary px-1 text-[9px] font-semibold leading-3 text-[var(--primary-fg)]" data-testid="nav-alert-badge">{activeAlerts > 99 ? "99+" : activeAlerts}</span>}
                  </NavLink>
                </Tooltip>
              ))}
            </div>
            <aside className="hidden w-52 shrink-0 flex-col border-r lg:flex" style={{ background: "var(--side-bg)", borderColor: "var(--side-border)" }}>
              <div className="label-font px-4 py-2 text-[0.68rem] uppercase tracking-widest text-muted">Explorer · BorderVision</div>
              <NavItems />
              <Disclaimer />
            </aside>
          </>
        ) : (
          <aside className="hidden shrink-0 flex-col border-r md:flex md:w-16 lg:w-60" style={{ background: "var(--side-bg)", borderColor: "var(--side-border)", backdropFilter: "var(--card-backdrop)" }}>
            <div className="border-b px-4 py-4 md:max-lg:flex md:max-lg:justify-center md:max-lg:px-0 lg:px-5" style={{ borderColor: "var(--side-border)" }}>
              <Brand />
            </div>
            <NavItems />
            <Disclaimer />
          </aside>
        )}

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex items-center gap-3 border-b px-4 py-2.5 sm:px-6"
            style={{ background: "var(--nav-bg)", borderColor: "var(--nav-border)", backdropFilter: "var(--nav-backdrop)", WebkitBackdropFilter: "var(--nav-backdrop)" }}>
            <button type="button" className="btn btn-ghost !px-2 md:hidden" aria-label="Open navigation" onClick={() => setDrawer(true)}>
              <Menu className="h-5 w-5" />
            </button>
            {activity ? (
              <div className="label-font -mb-2.5 flex items-center gap-2 self-end border-t-2 border-primary bg-app px-3 py-1.5 text-xs text-fg" data-testid="editor-tab">
                {current?.icon && <current.icon className="h-3.5 w-3.5 text-primary" aria-hidden="true" />}
                {current?.label || "Not found"}
              </div>
            ) : (
              <div className="min-w-0 truncate text-sm text-muted">
                <span className="hidden sm:inline">BorderVision AI / </span>
                <span className="font-medium text-fg">{current?.label || "Not found"}</span>
              </div>
            )}
            <div className="ml-auto flex items-center gap-3">
              <ActiveIndicator />
              <ThemeQuickSwitch className="hidden sm:flex" />
              <StatusBadge />
              <UserMenu />
            </div>
          </header>
          <main className="min-w-0 flex-1 overflow-y-auto p-4 sm:p-6">
            <div key={location.pathname} className="page-enter mx-auto w-full max-w-[1500px]">
              <Outlet />
            </div>
          </main>
        </div>
      </div>
      {activity && <StatusBar />}

      <Modal open={drawer} onClose={() => setDrawer(false)} title="Navigation" side>
        <div className="-m-5 flex flex-col"><NavItems onNavigate={() => setDrawer(false)} /><div className="p-3"><ThemeQuickSwitch /></div><Disclaimer /></div>
      </Modal>
    </div>
  );
}
