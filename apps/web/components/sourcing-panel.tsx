"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, Field, Input, Select, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";

export type Funnel = { stages: string[]; channels: Record<string, Record<string, number>>; total: Record<string, number>; invitations_sent: number; note: string };
export type LinkRow = { id: string; code: string; path: string; job_id: string | null; channel: string; label: string; agency_name: string | null;
  referrer: string | null; active: boolean; expires_at: string | null; visits: number; signups: number; applications: number };
type Suggest = { expert_id: string; name: string; headline: string | null; matched_skills: string[]; missing_skills: string[]; internal: boolean };
type Inv = { id: string; expert_id: string; name: string; status: string; reason: string | null };

const STAGE: Record<string, string> = { visits: "Link visits", applied: "Applied", reached_review: "Reached review", accepted: "Accepted" };

export function FunnelTable({ f }: { f: Funnel }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm" data-testid="funnel">
        <thead className="text-left text-xs text-muted"><tr><th className="py-1 pr-3 font-medium">Channel</th>{f.stages.map((s) => <th key={s} className="py-1 pr-3 font-medium">{STAGE[s] ?? s}</th>)}</tr></thead>
        <tbody>
          {Object.entries(f.channels).map(([ch, row]) => (
            <tr key={ch} className="border-t border-border"><td className="py-1 pr-3 capitalize">{ch}</td>{f.stages.map((s) => <td key={s} className="py-1 pr-3">{row[s]}</td>)}</tr>
          ))}
          <tr className="border-t border-border font-medium"><td className="py-1 pr-3">Total</td>{f.stages.map((s) => <td key={s} className="py-1 pr-3">{f.total[s]}</td>)}</tr>
        </tbody>
      </table>
      <p className="mt-1 text-xs text-muted">{f.note} Invitations sent: {f.invitations_sent}.</p>
    </div>
  );
}

export function LinkList({ links, onDeactivate }: { links: LinkRow[]; onDeactivate?: (id: string) => void }) {
  if (!links.length) return <p className="text-sm text-muted">No links yet.</p>;
  return (
    <ul className="space-y-2 text-sm">
      {links.map((l) => {
        const url = typeof window === "undefined" ? l.path : `${window.location.origin}${l.path}`;
        return (
          <li key={l.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-border p-2">
            <span className="font-medium">{l.label}</span><Badge>{l.channel}{l.agency_name ? `: ${l.agency_name}` : ""}</Badge>
            {!l.active && <Badge tone="neutral">Inactive</Badge>}
            <span className="text-xs text-muted">{l.visits} visits · {l.signups} sign-ups · {l.applications} applications</span>
            <span className="ml-auto flex gap-1">
              <Button size="sm" variant="ghost" onClick={() => { navigator.clipboard?.writeText(url).then(() => toast.success("Link copied", { description: url }), () => toast.error("Couldn't copy: select the link and copy it manually", { description: url })) ?? toast.error("Copying isn't available here", { description: url }); }}><Copy className="size-3.5" /> Copy</Button>
              {l.active && onDeactivate && <Button size="sm" variant="ghost" onClick={() => onDeactivate(l.id)}>Deactivate</Button>}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export function SourcingPanel({ jobId, published }: { jobId: string; published: boolean }) {
  const qc = useQueryClient();
  const sugg = useQuery({ queryKey: ["suggested", jobId], queryFn: () => api<Suggest[]>(`/ops/jobs/${jobId}/suggested-experts`) });
  const invs = useQuery({ queryKey: ["job-invitations", jobId], queryFn: () => api<Inv[]>(`/ops/jobs/${jobId}/invitations`) });
  const links = useQuery({ queryKey: ["links", jobId], queryFn: () => api<LinkRow[]>(`/ops/campaign-links?job_id=${jobId}`) });
  const funnel = useQuery({ queryKey: ["funnel", jobId], queryFn: () => api<Funnel>(`/ops/jobs/${jobId}/funnel`), refetchInterval: 10_000 });
  const [picked, setPicked] = useState<string[]>([]);
  const [message, setMessage] = useState("");
  const [link, setLink] = useState({ channel: "inbound", label: "", agency_name: "" });
  const refresh = () => ["suggested", "job-invitations", "links", "funnel"].forEach((k) => qc.invalidateQueries({ queryKey: [k, jobId] }));
  const invite = useMutation({
    mutationFn: () => post(`/ops/jobs/${jobId}/invitations`, { expert_ids: picked, message }),
    onSuccess: () => { setPicked([]); setMessage(""); refresh(); toast.success("Invitations sent"); },
    onError: (e) => toast.error((e as Error).message),
  });
  const revoke = useMutation({ mutationFn: (id: string) => post(`/ops/job-invitations/${id}/revoke`), onSuccess: refresh, onError: (e) => toast.error((e as Error).message) });
  const createLink = useMutation({
    mutationFn: () => post(`/ops/campaign-links`, { job_id: jobId, channel: link.channel, label: link.label, agency_name: link.agency_name || null }),
    onSuccess: () => { setLink({ channel: "inbound", label: "", agency_name: "" }); refresh(); toast.success("Link created"); },
    onError: (e) => toast.error((e as Error).message),
  });
  const deactivate = useMutation({ mutationFn: (id: string) => post(`/ops/campaign-links/${id}/deactivate`), onSuccess: refresh });

  return (
    <div className="grid gap-4 lg:grid-cols-2" data-testid="sourcing-panel">
      <Card className="space-y-3">
        <p className="font-semibold">Invite experts</p>
        {!published && <p className="text-sm text-warning">Publish the job before inviting.</p>}
        {sugg.isLoading ? <Spinner /> : sugg.isError ? <p className="text-sm text-danger">Couldn&apos;t load suggestions. <button className="underline" onClick={() => sugg.refetch()}>Try again</button></p> : !sugg.data?.length ? <p className="text-sm text-muted">No matching experts who haven&apos;t applied or been invited.</p> : (
          <ul className="max-h-72 space-y-1 overflow-y-auto text-sm">
            {sugg.data.map((s) => (
              <li key={s.expert_id}><label className="flex items-start gap-2">
                <input type="checkbox" className="mt-1" checked={picked.includes(s.expert_id)} onChange={(e) => setPicked(e.target.checked ? [...picked, s.expert_id] : picked.filter((x) => x !== s.expert_id))} />
                <span><span className="font-medium">{s.name}</span>{s.internal && <Badge className="ml-1" tone="info">In workforce</Badge>}<br />
                  <span className="text-xs text-muted">Matches {s.matched_skills.join(", ") || "–"}{s.missing_skills.length ? ` · missing ${s.missing_skills.join(", ")}` : ""}</span></span>
              </label></li>
            ))}
          </ul>
        )}
        <Textarea rows={2} placeholder="Message to include (optional)" value={message} onChange={(e) => setMessage(e.target.value)} />
        <Button size="sm" disabled={!picked.length || !published} loading={invite.isPending} onClick={() => invite.mutate()} data-testid="invite-selected">Invite {picked.length || ""}</Button>
        {(invs.data?.length ?? 0) > 0 && (
          <div className="border-t border-border pt-2 text-sm">
            <p className="text-xs font-semibold uppercase text-muted">Invited</p>
            {invs.data!.map((i) => <p key={i.id} className="flex items-center gap-2">{i.name} <StatusBadge status={i.status} /> <span className="text-xs text-muted">{i.reason}</span>
              {["sent", "viewed"].includes(i.status) && <Button size="sm" variant="ghost" onClick={() => revoke.mutate(i.id)}>Revoke</Button>}</p>)}
          </div>
        )}
      </Card>
      <div className="space-y-4">
        <Card className="space-y-3">
          <p className="font-semibold">Campaign and agency links</p>
          <div className="grid gap-2 sm:grid-cols-3">
            <Field label="Channel" htmlFor="lc"><Select id="lc" value={link.channel} onChange={(e) => setLink({ ...link, channel: e.target.value })}><option value="inbound">Campaign (inbound)</option><option value="outbound">Outbound outreach</option><option value="agency">Agency</option></Select></Field>
            <Field label="Label" htmlFor="ll"><Input id="ll" value={link.label} onChange={(e) => setLink({ ...link, label: e.target.value })} placeholder="e.g. Newsletter Dec" /></Field>
            {link.channel === "agency" && <Field label="Agency" htmlFor="la"><Input id="la" value={link.agency_name} onChange={(e) => setLink({ ...link, agency_name: e.target.value })} /></Field>}
          </div>
          <Button size="sm" disabled={link.label.trim().length < 2} loading={createLink.isPending} onClick={() => createLink.mutate()}>Create link</Button>
          {links.isError ? <p className="text-sm text-danger">Couldn&apos;t load links. <button className="underline" onClick={() => links.refetch()}>Try again</button></p>
            : links.isLoading ? <Spinner /> : <LinkList links={links.data ?? []} onDeactivate={(id) => deactivate.mutate(id)} />}
          <p className="text-xs text-muted">Links record where people came from. They don&apos;t change who can see or apply for this job.</p>
        </Card>
        <Card><p className="mb-2 font-semibold">Funnel by source</p>{funnel.data ? <FunnelTable f={funnel.data} /> : funnel.isError ? <p className="text-sm text-danger">Couldn&apos;t load the funnel. <button className="underline" onClick={() => funnel.refetch()}>Try again</button></p> : <Spinner />}</Card>
      </div>
    </div>
  );
}
