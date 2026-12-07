"use client";
import Link from "next/link";
import { ThemeToggle } from "@/components/theme-toggle";
import { LinkButton } from "@/components/ui";
import { homeFor, useMe } from "@/lib/auth";

export function PublicHeader() {
  const { data: me } = useMe();
  return (
    <header className="sticky top-0 z-30 border-b border-border bg-background/80 backdrop-blur-md">
      <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4 sm:px-6">
        <Link href="/" className="flex items-center gap-2.5 rounded-md" aria-label="Aptura home">
          <span className="grid size-7 place-items-center rounded-md bg-primary text-[13px] font-bold text-primary-foreground" aria-hidden>A</span>
          <span className="text-[15px] font-semibold tracking-tight">Aptura</span>
          <span className="hidden text-xs text-muted sm:inline">Expert work</span>
        </Link>
        <div className="flex items-center gap-1.5 sm:gap-2">
          <ThemeToggle />
          {me ? (
            <LinkButton href={homeFor(me)} size="sm">My workspace</LinkButton>
          ) : (
            <>
              <LinkButton href="/login" variant="ghost" size="sm">Sign in</LinkButton>
              <LinkButton href="/register" size="sm">Create profile</LinkButton>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
