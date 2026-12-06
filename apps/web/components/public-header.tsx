"use client";
import Link from "next/link";
import { ThemeToggle } from "@/components/theme-toggle";
import { LinkButton } from "@/components/ui";
import { homeFor, useMe } from "@/lib/auth";

export function PublicHeader() {
  const { data: me } = useMe();
  return (
    <header className="border-b border-border bg-surface">
      <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3">
        <Link href="/" className="flex items-center gap-2">
          <span className="grid size-8 place-items-center rounded-lg bg-primary font-bold text-primary-foreground">A</span>
          <span className="font-semibold">Aptura</span>
        </Link>
        <div className="flex items-center gap-2">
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
