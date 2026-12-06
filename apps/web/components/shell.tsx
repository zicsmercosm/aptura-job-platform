"use client";
import { LogOut, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { NotificationsBell } from "@/components/notifications";
import { ThemeToggle } from "@/components/theme-toggle";
import { Spinner } from "@/components/ui";
import { useLogout, useRequireRole } from "@/lib/auth";
import { cn } from "@/lib/cn";

export type NavItem = { href: string; label: string; icon: LucideIcon; exact?: boolean };

export function Shell({ role, nav, brand, children, dense }: { role: "expert" | "ops"; nav: NavItem[]; brand: string; children: React.ReactNode; dense?: boolean }) {
  const { me, ready } = useRequireRole(role);
  const path = usePathname();
  const logout = useLogout();
  if (!ready || !me) return <div className="p-8"><Spinner /></div>;
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-border bg-surface md:flex">
        <Link href={role === "ops" ? "/ops" : "/expert"} className="flex items-center gap-2 px-5 py-5">
          <span className="grid size-8 place-items-center rounded-lg bg-primary font-bold text-primary-foreground">A</span>
          <span className="leading-tight"><span className="block font-semibold">Aptura</span><span className="block text-xs text-muted">{brand}</span></span>
        </Link>
        <nav className="flex-1 space-y-0.5 px-3" aria-label="Main">
          {nav.map(({ href, label, icon: Icon, exact }) => {
            const active = exact ? path === href : path === href || path.startsWith(href + "/");
            return (
              <Link key={href} href={href} aria-current={active ? "page" : undefined}
                className={cn("flex items-center gap-3 rounded-lg px-3 py-2 text-sm", active ? "bg-info-soft font-medium text-primary" : "text-muted hover:bg-surface-2 hover:text-foreground")}>
                <Icon className="size-4" /> {label}
              </Link>
            );
          })}
        </nav>
        <div className="border-t border-border p-4 text-sm">
          <p className="truncate font-medium">{me.full_name}</p>
          <p className="truncate text-xs text-muted">{me.email}</p>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center justify-between gap-3 border-b border-border bg-background/90 px-4 py-2.5 backdrop-blur md:px-8">
          <nav className="flex gap-1 overflow-x-auto md:hidden" aria-label="Main mobile">
            {nav.map(({ href, label }) => <Link key={href} href={href} className="whitespace-nowrap rounded-md px-2 py-1 text-sm hover:bg-surface-2">{label}</Link>)}
          </nav>
          <div className="hidden text-sm text-muted md:block">{role === "ops" ? "Operations back-office" : "Expert portal"}</div>
          <div className="flex items-center gap-2">
            <ThemeToggle />
            <NotificationsBell />
            <button onClick={logout} className="rounded-lg p-2 hover:bg-surface-2" aria-label="Sign out" title="Sign out"><LogOut className="size-5" /></button>
          </div>
        </header>
        <main className={cn("mx-auto w-full flex-1 px-4 py-8 md:px-8", dense ? "max-w-7xl" : "max-w-5xl")}>{children}</main>
      </div>
    </div>
  );
}
