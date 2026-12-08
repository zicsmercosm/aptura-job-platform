"use client";
import { ChevronRight, LogOut, Menu, PanelLeftClose, PanelLeftOpen, X, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";
import { createPortal } from "react-dom";
import { motion, transitions } from "@/components/motion";
import { NotificationsBell } from "@/components/notifications";
import { ThemeToggle } from "@/components/theme-toggle";
import { Drawer, PageSkeleton } from "@/components/ui";
import { useLogout, useRequireRole } from "@/lib/auth";
import { setDisplayTimeZone } from "@/lib/format";
import { cn } from "@/lib/cn";

export type NavItem = { href: string; label: string; icon: LucideIcon; exact?: boolean; adminOnly?: boolean };
export type NavGroup = { label: string; items: NavItem[] };

const COLLAPSE_KEY = "aptura:sidebar-collapsed"; // cosmetic preference: browser-local only, never sent to the API

const isActive = (path: string, { href, exact }: NavItem) => (exact ? path === href : path === href || path.startsWith(href + "/"));

/** The nav item that owns the current path (longest matching prefix), for breadcrumbs. */
function locate(path: string, groups: NavGroup[]) {
  let best: { group: NavGroup; item: NavItem } | null = null;
  for (const group of groups) for (const item of group.items) {
    if (isActive(path, item) && (!best || item.href.length > best.item.href.length)) best = { group, item };
  }
  return best;
}

function detailLabel(path: string, base: string) {
  const rest = path.slice(base.length).split("/").filter(Boolean);
  if (!rest.length) return null;
  const last = rest[rest.length - 1];
  return last === "new" ? "New" : last === "generate" ? "Generate with AI" : "Details";
}

function initials(name: string) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join("") || "?";
}

function useCollapsed() {
  const [collapsed, setCollapsed] = React.useState(() => {
    if (typeof window === "undefined") return false;
    try { return window.localStorage.getItem(COLLAPSE_KEY) === "1"; } catch { return false; /* storage blocked: start expanded */ }
  });
  const toggle = React.useCallback(() => setCollapsed((c) => {
    try { window.localStorage.setItem(COLLAPSE_KEY, c ? "0" : "1"); } catch { /* private mode: keep it in memory */ }
    return !c;
  }), []);
  return [collapsed, toggle] as const;
}

/** Tooltip for icon-only navigation. Rendered in a portal so the scrollable nav doesn't clip it. */
function useTooltip(enabled: boolean) {
  const [tip, setTip] = React.useState<{ text: string; top: number; left: number } | null>(null);
  const show = (text: string) => (e: React.SyntheticEvent<HTMLElement>) => {
    if (!enabled) return;
    const r = e.currentTarget.getBoundingClientRect();
    setTip({ text, top: r.top + r.height / 2, left: r.right + 8 });
  };
  const hide = () => setTip(null);
  React.useEffect(() => { if (!enabled) setTip(null); }, [enabled]);
  const node = tip && typeof document !== "undefined"
    ? createPortal(
      <div aria-hidden className="pointer-events-none fixed z-[60] -translate-y-1/2 rounded-md bg-foreground px-2 py-1 text-xs font-medium text-background shadow-pop" style={{ top: tip.top, left: tip.left }}>{tip.text}</div>,
      document.body)
    : null;
  return { show, hide, node };
}

function NavList({ groups, path, collapsed, pillId, onNavigate, tooltip }: { groups: NavGroup[]; path: string; collapsed: boolean; pillId: string; onNavigate?: () => void; tooltip?: ReturnType<typeof useTooltip> }) {
  return (
    <div className="space-y-5">
      {groups.map((g) => (
        <div key={g.label} role="group" aria-label={g.label}>
          {collapsed
            ? <div className="mx-3 mb-2 h-px bg-border" aria-hidden />
            : <p className="mb-1 px-3 text-[11px] font-medium uppercase tracking-wider text-subtle" aria-hidden>{g.label}</p>}
          <ul className="space-y-px">
            {g.items.map((item) => {
              const active = isActive(path, item);
              const Icon = item.icon;
              return (
                <li key={item.href}>
                  <Link href={item.href} aria-current={active ? "page" : undefined} onClick={onNavigate}
                    onMouseEnter={tooltip?.show(item.label)} onMouseLeave={tooltip?.hide} onFocus={tooltip?.show(item.label)} onBlur={tooltip?.hide}
                    className={cn("relative flex h-8 items-center gap-2.5 rounded-md text-[13px] font-medium outline-offset-0 transition-colors",
                      collapsed ? "justify-center px-0" : "px-3",
                      active ? "text-foreground" : "text-muted hover:bg-surface-3/70 hover:text-foreground")}>
                    {active && <motion.span layoutId={pillId} className="absolute inset-0 rounded-md bg-surface-3 ring-1 ring-inset ring-border" transition={transitions.layout} aria-hidden />}
                    {active && !collapsed && <motion.span layoutId={`${pillId}-bar`} className="absolute -left-3 top-1.5 bottom-1.5 w-0.5 rounded-r bg-primary" transition={transitions.layout} aria-hidden />}
                    <Icon className={cn("relative size-4 shrink-0", active && "text-primary")} aria-hidden />
                    <span className={cn("relative truncate", collapsed && "sr-only")}>{item.label}</span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}

function Brand({ home, brand, collapsed }: { home: string; brand: string; collapsed?: boolean }) {
  return (
    <Link href={home} className="flex min-w-0 items-center gap-2.5 rounded-md" aria-label={`Aptura ${brand} home`}>
      <span className="grid size-7 shrink-0 place-items-center rounded-md bg-primary text-[13px] font-bold text-primary-foreground" aria-hidden>A</span>
      {!collapsed && <span className="min-w-0 leading-tight"><span className="block text-sm font-semibold">Aptura</span><span className="block truncate text-[11px] text-muted">{brand}</span></span>}
    </Link>
  );
}

function Account({ name, email, role, collapsed }: { name: string; email: string; role: string; collapsed?: boolean }) {
  return (
    <div className={cn("flex items-center gap-2.5", collapsed && "justify-center")} title={collapsed ? `${name} · ${email}` : undefined}>
      <span className="grid size-8 shrink-0 place-items-center rounded-full bg-primary-soft text-xs font-semibold text-primary" aria-hidden>{initials(name)}</span>
      <div className={cn("min-w-0 text-sm", collapsed && "sr-only")}>
        <p className="truncate font-medium leading-tight">{name}</p>
        <p className="truncate text-xs text-muted">{email}</p>
        <p className="sr-only">Signed in as {role}</p>
      </div>
    </div>
  );
}

export function Shell({ role, nav, brand, children, dense, headerSlot, drawerSlot }: { role: "expert" | "ops"; nav: NavGroup[] | NavItem[]; brand: string; children: React.ReactNode; dense?: boolean; headerSlot?: React.ReactNode; drawerSlot?: React.ReactNode }) {
  const { me, ready } = useRequireRole(role);
  const path = usePathname();
  const logout = useLogout();
  const [collapsed, toggleCollapsed] = useCollapsed();
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const tooltip = useTooltip(collapsed);
  const isAdmin = !!me?.roles.includes("admin");
  // Hiding admin items is presentation only: the API refuses admin calls from anyone else.
  const groups: NavGroup[] = React.useMemo(() => {
    const all = nav.length && "items" in nav[0]! ? (nav as NavGroup[]) : [{ label: "Menu", items: nav as NavItem[] }];
    return all.map((g) => ({ ...g, items: g.items.filter((i) => !i.adminOnly || isAdmin) })).filter((g) => g.items.length);
  }, [nav, isAdmin]);
  React.useEffect(() => setMobileOpen(false), [path]);

  if (!ready || !me) return <div className="mx-auto max-w-5xl p-8"><PageSkeleton label="Loading your workspace" /></div>;
  // Before any page content renders: timestamps use this account's saved zone (or the browser's when it has none).
  setDisplayTimeZone(me.timezone);

  const home = role === "ops" ? "/ops" : "/expert";
  const where = locate(path, groups);
  const detail = where ? detailLabel(path, where.item.href) : null;
  const roleLabel = role === "ops" ? (me.roles.includes("admin") ? "Admin" : "Operations") : "Expert";

  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only z-[70] rounded-md bg-surface px-3 py-2 text-sm font-medium shadow-pop focus:not-sr-only focus:fixed focus:left-3 focus:top-3">Skip to content</a>

      <motion.aside initial={false} animate={{ width: collapsed ? 64 : 244 }} transition={transitions.layout}
        className="sticky top-0 hidden h-screen shrink-0 flex-col overflow-hidden border-r border-border bg-surface md:flex">
        <div className={cn("flex h-14 shrink-0 items-center border-b border-border", collapsed ? "justify-center px-2" : "justify-between pl-4 pr-2")}>
          {!collapsed && <Brand home={home} brand={brand} />}
          <button type="button" onClick={toggleCollapsed} aria-expanded={!collapsed} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            onMouseEnter={tooltip.show("Expand sidebar")} onMouseLeave={tooltip.hide}
            className="grid size-8 place-items-center rounded-md text-muted transition-colors hover:bg-surface-3 hover:text-foreground">
            {collapsed ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
          </button>
        </div>
        <nav className="scroll-thin min-h-0 flex-1 overflow-y-auto overflow-x-hidden px-3 py-4" aria-label="Main">
          <NavList groups={groups} path={path} collapsed={collapsed} pillId={`nav-${role}`} tooltip={tooltip} />
        </nav>
        <div className={cn("shrink-0 border-t border-border", collapsed ? "p-2 py-3" : "p-3")}>
          <Account name={me.full_name} email={me.email} role={roleLabel} collapsed={collapsed} />
        </div>
        {tooltip.node}
      </motion.aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-border bg-background/85 px-3 backdrop-blur-md supports-[backdrop-filter]:bg-background/70 sm:px-4 md:px-8">
          <div className="flex min-w-0 items-center gap-2">
            <button type="button" onClick={() => setMobileOpen(true)} aria-label="Open navigation" aria-expanded={mobileOpen}
              className="grid size-9 place-items-center rounded-md text-foreground hover:bg-surface-3 md:hidden"><Menu className="size-5" /></button>
            <span className="md:hidden"><Brand home={home} brand={brand} collapsed /></span>
            {headerSlot}
            <nav aria-label="Breadcrumb" className="hidden min-w-0 lg:block">
              <ol className="flex min-w-0 items-center gap-1.5 text-[13px] text-muted">
                <li className="whitespace-nowrap">{role === "ops" ? "Operations" : "Expert portal"}</li>
                {where && <>
                  <li aria-hidden><ChevronRight className="size-3.5 text-subtle" /></li>
                  <li className="whitespace-nowrap">{where.group.label}</li>
                  <li aria-hidden><ChevronRight className="size-3.5 text-subtle" /></li>
                  <li className="truncate">{detail
                    ? <Link href={where.item.href} className="hover:text-foreground">{where.item.label}</Link>
                    : <span aria-current="page" className="font-medium text-foreground">{where.item.label}</span>}</li>
                  {detail && <>
                    <li aria-hidden><ChevronRight className="size-3.5 text-subtle" /></li>
                    <li aria-current="page" className="whitespace-nowrap font-medium text-foreground">{detail}</li>
                  </>}
                </>}
              </ol>
            </nav>
          </div>
          <div className="flex items-center gap-1 sm:gap-1.5">
            <ThemeToggle />
            <NotificationsBell />
            <span className="mx-1 hidden h-5 w-px bg-border sm:block" aria-hidden />
            <button type="button" onClick={logout} className="grid size-9 place-items-center rounded-md text-muted transition-colors hover:bg-surface-3 hover:text-foreground" aria-label="Sign out" title="Sign out"><LogOut className="size-[18px]" /></button>
          </div>
        </header>
        <main id="main" tabIndex={-1} className={cn("mx-auto w-full flex-1 px-4 py-6 outline-none sm:px-6 sm:py-8 md:px-8", dense ? "max-w-7xl" : "max-w-5xl")}>{children}</main>
      </div>

      <Drawer open={mobileOpen} onClose={() => setMobileOpen(false)} title={`${brand} navigation`} hideTitle>
        <div className="flex h-14 shrink-0 items-center justify-between border-b border-border pl-4 pr-2">
          <Brand home={home} brand={brand} />
          <button type="button" onClick={() => setMobileOpen(false)} aria-label="Close navigation" data-autofocus className="grid size-9 place-items-center rounded-md text-muted hover:bg-surface-3 hover:text-foreground"><X className="size-5" /></button>
        </div>
        {drawerSlot && <div className="shrink-0 border-b border-border p-3">{drawerSlot}</div>}
        <nav className="scroll-thin min-h-0 flex-1 overflow-y-auto px-3 py-4" aria-label="Main mobile">
          <NavList groups={groups} path={path} collapsed={false} pillId={`nav-${role}-mobile`} onNavigate={() => setMobileOpen(false)} />
        </nav>
        <div className="flex shrink-0 items-center justify-between gap-2 border-t border-border p-3">
          <Account name={me.full_name} email={me.email} role={roleLabel} />
          <button type="button" onClick={logout} className="grid size-9 shrink-0 place-items-center rounded-md text-muted hover:bg-surface-3 hover:text-foreground" aria-label="Sign out from menu"><LogOut className="size-[18px]" /></button>
        </div>
      </Drawer>
    </div>
  );
}
