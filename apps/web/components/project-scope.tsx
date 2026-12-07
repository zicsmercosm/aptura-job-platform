"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderLock, Layers } from "lucide-react";
import * as React from "react";
import { Empty, PageSkeleton, Select } from "@/components/ui";
import { api, setProjectScope } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { cn } from "@/lib/cn";

export type ScopeInfo = {
  is_admin: boolean; permissions: string[]; permission_labels: Record<string, string>;
  can_select_all: boolean; can_select_platform: boolean;
  projects: { id: string; name: string; status: string; client?: string | null }[];
};

/** "all" (admins), a project id, "platform" (shared work for permission holders) or "none" (nothing assigned). */
export type Selection = string;

type Ctx = {
  info: ScopeInfo | undefined;
  selection: Selection;
  projectId: string | null; // the selected project, when one is selected
  projectName: string | null;
  select: (s: Selection) => void;
  has: (permission: string) => boolean;
};

const ScopeContext = React.createContext<Ctx | null>(null);
const storageKey = (userId: string) => `aptura:project-scope:${userId}`; // a view preference, never trusted by the API

export function useProjectScope(): Ctx {
  const ctx = React.useContext(ScopeContext);
  if (!ctx) throw new Error("useProjectScope outside ProjectScopeProvider");
  return ctx;
}

/** Optional variant for components shared with the expert portal. */
export const useOptionalProjectScope = () => React.useContext(ScopeContext);

function defaultSelection(info: ScopeInfo, stored: string | null): Selection {
  const valid = (s: string | null) => !!s && (
    (s === "all" && info.can_select_all) || (s === "platform" && info.can_select_platform) || info.projects.some((p) => p.id === s));
  if (valid(stored)) return stored!;
  if (info.can_select_all) return "all";
  if (info.projects.length) return info.projects[0]!.id;
  if (info.can_select_platform) return "platform";
  return "none";
}

export function ProjectScopeProvider({ children }: { children: React.ReactNode }) {
  const { data: me } = useMe();
  const qc = useQueryClient();
  // Read without a scope header (the endpoint ignores it): what this user may select right now.
  const scopeQuery = useQuery({ queryKey: ["ops-scope-info", me?.id], queryFn: () => api<ScopeInfo>("/ops/scope"),
                                enabled: !!me, staleTime: 30_000, refetchInterval: 60_000 });
  const info = scopeQuery.data;
  const [selection, setSelection] = React.useState<Selection | null>(null);

  const apply = React.useCallback((next: Selection) => {
    // Order matters: change the header first, so nothing refetches under the old project, then drop every cached
    // ops answer (in-flight ones are cancelled, and the API layer discards any that still arrive).
    setProjectScope(next === "none" ? null : next);
    void qc.cancelQueries();
    qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" && q.queryKey[0] !== "ops-scope-info" });
    setSelection(next);
    if (me) { try { window.localStorage.setItem(storageKey(me.id), next); } catch { /* storage blocked: memory only */ } }
  }, [qc, me]);

  // First load, and whenever the user's access changes (revocation, new assignment): keep a valid selection.
  React.useEffect(() => {
    if (!info || !me) return;
    let stored: string | null = null;
    try { stored = window.localStorage.getItem(storageKey(me.id)); } catch { /* ignore */ }
    const want = defaultSelection(info, selection ?? stored);
    if (want !== selection) apply(want);
  }, [info, me, selection, apply]);

  // The API said the selected project is no longer ours: re-read access and move on.
  React.useEffect(() => {
    const onForbidden = () => { void scopeQuery.refetch(); };
    window.addEventListener("aptura:scope-forbidden", onForbidden);
    return () => window.removeEventListener("aptura:scope-forbidden", onForbidden);
  }, [scopeQuery]);

  const project = info?.projects.find((p) => p.id === selection) ?? null;
  const value = React.useMemo<Ctx>(() => ({
    info, selection: selection ?? "none", projectId: project?.id ?? null, projectName: project?.name ?? null,
    select: apply, has: (perm) => !!info && (info.is_admin || info.permissions.includes(perm)),
  }), [info, selection, project, apply]);

  return <ScopeContext.Provider value={value}>{children}</ScopeContext.Provider>;
}

export function ProjectSwitcher({ className, id = "project-switcher" }: { className?: string; id?: string }) {
  const { info, selection, select } = useProjectScope();
  if (!info || selection === "none") return null;
  const options: { value: string; label: string }[] = [
    ...(info.can_select_all ? [{ value: "all", label: "All projects" }] : []),
    ...info.projects.map((p) => ({ value: p.id, label: p.name + (p.status !== "open" ? ` (${p.status})` : "") })),
    ...(info.can_select_platform ? [{ value: "platform", label: "Shared platform work" }] : []),
  ];
  if (options.length < 2 && !info.is_admin) {
    return (
      <span className={cn("flex min-w-0 items-center gap-1.5 rounded-md border border-border bg-surface px-2.5 py-1.5 text-[13px] font-medium", className)}>
        <Layers className="size-3.5 shrink-0 text-muted" aria-hidden /><span className="sr-only">Project: </span>
        <span className="truncate">{options[0]?.label}</span>
      </span>
    );
  }
  return (
    <span className={cn("flex min-w-0 items-center gap-1.5", className)}>
      <label htmlFor={id} className="sr-only">Project</label>
      <Layers className="size-3.5 shrink-0 text-muted" aria-hidden />
      <Select id={id} data-testid="project-switcher" value={selection} onChange={(e) => select(e.target.value)} className="h-8 min-w-0 max-w-[14rem] py-0 text-[13px]">
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </Select>
    </span>
  );
}

/** Page content, remounted on every switch so page state (forms, assistant conversations) never carries over. */
export function ScopedContent({ children }: { children: React.ReactNode }) {
  const { info, selection } = useProjectScope();
  if (!info) return <PageSkeleton label="Loading your projects" />;
  if (selection === "none") {
    return (
      <Empty icon={FolderLock} title="No projects assigned yet" className="mt-10">
        An admin gives operations staff access to projects. Once you&apos;re assigned, the project appears here and in the
        project switcher.
      </Empty>
    );
  }
  return <React.Fragment key={selection}>{children}</React.Fragment>;
}

/** For pages that work on one project at a time (compliance workspace, staffing): ask for one when "All" is selected. */
export function NeedsProject({ what, children }: { what: string; children: (projectId: string, projectName: string) => React.ReactNode }) {
  const { info, projectId, projectName, select } = useProjectScope();
  if (projectId && projectName) return <>{children(projectId, projectName)}</>;
  return (
    <Empty icon={Layers} title={`Pick a project to see ${what}`} className="mt-6"
      action={info?.projects.length ? (
        <Select aria-label="Project" defaultValue="" onChange={(e) => e.target.value && select(e.target.value)} className="w-64">
          <option value="" disabled>Choose a project</option>
          {info.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </Select>
      ) : undefined}>
      This page works on one project at a time.
    </Empty>
  );
}
