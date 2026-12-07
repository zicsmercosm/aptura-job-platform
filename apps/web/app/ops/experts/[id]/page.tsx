"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import { toast } from "sonner";
import { ProfileSummary } from "@/components/profile-summary";
import { Badge, Button, Card, ErrorBox, PageHeader, PageSkeleton, SectionHeader, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import { date, dateTime, label } from "@/lib/format";
import type { Membership, Profile } from "@/lib/types";

type Rec = {
  profile: Profile;
  readiness: { ready: boolean; offer: string; identity: string; identity_reason: string | null; msa: string; blockers: { code: string; message: string }[] };
  applications: { id: string; job_id: string; job_title: string; job_type: string; status: string; submitted_at: string; decision_reason: string | null; steps: { name: string; status: string; carried_over: boolean }[] }[];
  attempts: { id: string; assessment: string; version: number; attempt_no: number; status: string; auto_score: number | null; final_score: number | null; grading_source: string | null; decision_reason: string | null; submitted_at: string | null; valid_until: string | null }[];
  offers: { id: string; status: string; rate: string | null; currency: string; created_at: string }[];
  identity: { id: string; status: string; document_type: string; document_id: string | null; reason: string | null; created_at: string }[];
  contracts: { name: string; version: number; signed_at: string; typed_name: string; sha256: string }[];
  memberships: Membership[];
  documents: { id: string; kind: string; filename: string; status: string; created_at: string }[];
  notes: { id: string; body: string; author: string | null; created_at: string }[];
  integrity_signals: { id: string; kind: string; details: Record<string, unknown>; status: string; related_expert_id: string; related_expert_name: string | null }[];
  pools: string[];
  timeline: { at: string; actor: string; action: string; entity_type: string; from_state: string | null; to_state: string | null; reason: string | null }[];
};

export default function ExpertRecord({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const { data: r, isLoading, error } = useQuery({ queryKey: ["expert", id], queryFn: () => api<Rec>(`/ops/experts/${id}`), refetchInterval: 5000 });
  const [note, setNote] = useState("");
  const refresh = () => qc.invalidateQueries({ queryKey: ["expert", id] });
  const addNote = useMutation({ mutationFn: () => post(`/ops/experts/${id}/notes`, { body: note }), onSuccess: () => { setNote(""); refresh(); }, onError: (e) => toast.error((e as Error).message) });
  const resolve = useMutation({ mutationFn: ({ sid, status }: { sid: string; status: string }) => post(`/ops/integrity/${sid}?status=${status}`), onSuccess: refresh, onError: (e) => toast.error((e as Error).message) });
  const retry = useMutation({ mutationFn: (did: string) => post(`/ops/documents/${did}/retry`), onSuccess: () => { toast.success("CV queued for processing"); refresh(); }, onError: (e) => toast.error((e as Error).message) });
  if (isLoading) return <PageSkeleton label="Loading expert record" rows={3} />;
  if (error || !r) return <ErrorBox error={error} />;
  const p = r.profile;
  const openSignals = r.integrity_signals.filter((s) => s.status === "open");

  return (
    <>
      <PageHeader
        title={p.full_name}
        subtitle={<span className="flex flex-wrap items-center gap-2">{p.email}{p.phone && ` · ${p.phone}`} <StatusBadge status={r.readiness.ready ? "ready_to_staff" : "qualified_not_ready"} />{r.pools.map((x) => <Badge key={x}>{x}</Badge>)}{p.profile_confirmed_at ? <span className="text-xs">Profile v{p.profile_version} confirmed {date(p.profile_confirmed_at)}</span> : <Badge tone="warning">Profile not confirmed</Badge>}</span>}
      />
      {openSignals.length > 0 && (
        <Card className="mb-6 space-y-2 border-warning-border bg-warning-soft/40">
          <SectionHeader title="Possible duplicate account" description="A signal from matching account details, not proof. Check both records before confirming." />
          {openSignals.map((s) => (
            <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span>{label(s.kind)} with <Link className="font-medium text-primary hover:underline" href={`/ops/experts/${s.related_expert_id}`}>{s.related_expert_name ?? "another expert"}</Link></span>
              <span className="flex gap-2"><Button size="sm" variant="secondary" onClick={() => resolve.mutate({ sid: s.id, status: "dismissed" })}>Not a duplicate</Button><Button size="sm" variant="danger" onClick={() => resolve.mutate({ sid: s.id, status: "confirmed" })}>Confirm duplicate</Button></span>
            </div>
          ))}
        </Card>
      )}
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="space-y-6">
          <Card><SectionHeader className="mb-3" title="Onboarding" />
            <div className="flex flex-wrap gap-4 text-sm"><span>Offer <StatusBadge status={r.readiness.offer} /></span><span>Identity <StatusBadge status={r.readiness.identity} /></span><span>MSA <StatusBadge status={r.readiness.msa} /></span></div>
            {r.readiness.blockers.length > 0 && <ul className="mt-2 ml-4 list-disc text-sm text-muted">{r.readiness.blockers.map((b) => <li key={b.code}>{b.message}</li>)}</ul>}
            {r.contracts.map((c, i) => <p key={i} className="mt-2 text-xs text-muted">Signed {c.name} v{c.version} as “{c.typed_name}” on {dateTime(c.signed_at)} · sha256 {c.sha256.slice(0, 12)}…</p>)}
            {r.identity.filter((i) => i.document_id).slice(0, 1).map((i) => <a key={i.id} className="mt-2 inline-block text-sm text-primary hover:underline" href={`/api/v1/documents/${i.document_id}/download`} target="_blank" rel="noreferrer">View latest ID document ({i.status})</a>)}
          </Card>

          <Card><SectionHeader className="mb-3" title="Projects" />
            {r.memberships.length === 0 ? <p className="text-sm text-muted">No project history yet.</p> : (
              <ul className="divide-y divide-border text-sm">{r.memberships.map((m) => <li key={m.id} className="flex items-center justify-between py-2"><Link href={`/ops/projects/${m.project_id}`} className="hover:text-primary">{m.project_name}</Link><span className="flex items-center gap-2 text-muted">{m.end_reason && <span className="max-w-[16rem] truncate" title={m.end_reason}>{m.end_reason}</span>}<StatusBadge status={m.status} /></span></li>)}</ul>
            )}
          </Card>

          <Card><SectionHeader className="mb-3" title="Applications" />
            {r.applications.length === 0 ? <p className="text-sm text-muted">None.</p> : (
              <ul className="divide-y divide-border text-sm">{r.applications.map((a) => (
                <li key={a.id} className="py-2">
                  <div className="flex items-center justify-between"><Link href={`/ops/jobs/${a.job_id}`} className="font-medium hover:text-primary">{a.job_title}</Link><StatusBadge status={a.status} /></div>
                  <p className="text-xs text-muted">Applied {date(a.submitted_at)} · {a.steps.map((s) => `${s.name}: ${label(s.status)}${s.carried_over ? " (carried over)" : ""}`).join(" · ") || "no steps"}</p>
                  {a.decision_reason && <p className="text-xs">Note: {a.decision_reason}</p>}
                </li>
              ))}</ul>
            )}
          </Card>

          <Card><SectionHeader className="mb-3" title="Assessment attempts" />
            {r.attempts.length === 0 ? <p className="text-sm text-muted">None.</p> : (
              <table className="w-full text-sm"><tbody>{r.attempts.map((t) => (
                <tr key={t.id} className="border-t border-border first:border-t-0">
                  <td className="py-2"><Link href={`/ops/reviews/${t.id}`} className="hover:text-primary">{t.assessment} v{t.version}</Link><p className="text-xs text-muted">Attempt {t.attempt_no} · {dateTime(t.submitted_at)}{t.valid_until && ` · valid until ${date(t.valid_until)}`}</p></td>
                  <td className="tnum py-2 text-right font-medium">{t.final_score ?? t.auto_score ?? "–"}{(t.final_score ?? t.auto_score) != null && "%"}</td>
                  <td className="py-2 pl-3 text-right"><StatusBadge status={t.status} /></td>
                </tr>
              ))}</tbody></table>
            )}
          </Card>

          <Card><SectionHeader className="mb-3" title="History" />
            <ol className="relative ml-2 border-l border-border text-sm">
              {r.timeline.map((ev, i) => (
                <li key={i} className="mb-3 ml-4">
                  <span className="absolute -left-1.5 mt-1.5 h-3 w-3 rounded-full border-2 border-surface bg-primary" />
                  <p><span className="font-medium">{label(ev.action)}</span>{ev.to_state && <span className="text-muted"> {ev.from_state ? `${label(ev.from_state)} → ` : "→ "}{label(ev.to_state)}</span>}</p>
                  <p className="text-xs text-muted">{dateTime(ev.at)} · {ev.actor}</p>
                  {ev.reason && <p className="text-xs">“{ev.reason}”</p>}
                </li>
              ))}
            </ol>
          </Card>
        </div>

        <div className="space-y-6">
          <Card><SectionHeader className="mb-3" title="Profile" /><ProfileSummary p={p} />
            {p.cv && ["failed", "manual_required"].includes(p.cv.processing_status) && <Button size="sm" variant="secondary" className="mt-3" loading={retry.isPending} onClick={() => retry.mutate(p.cv!.id)}>Retry CV processing</Button>}
          </Card>
          <Card><SectionHeader className="mb-3" title="Internal notes" />
            <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (note.trim()) addNote.mutate(); }}>
              <Textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Visible to ops only" aria-label="New note" />
              <Button size="sm" type="submit" loading={addNote.isPending} disabled={!note.trim()}>Add note</Button>
            </form>
            <ul className="mt-4 space-y-3 text-sm">{r.notes.map((n) => <li key={n.id} className="rounded-lg bg-surface-2 p-2.5"><p className="whitespace-pre-wrap">{n.body}</p><p className="mt-1 text-xs text-muted">{n.author ?? "Ops"} · {dateTime(n.created_at)}</p></li>)}</ul>
          </Card>
          {r.integrity_signals.some((s) => s.status !== "open") && (
            <Card><SectionHeader className="mb-2" title="Resolved signals" />
              {r.integrity_signals.filter((s) => s.status !== "open").map((s) => <p key={s.id} className="text-sm text-muted">{label(s.kind)} with {s.related_expert_name}: {s.status}</p>)}
            </Card>
          )}
        </div>
      </div>
    </>
  );
}
