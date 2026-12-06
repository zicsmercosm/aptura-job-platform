"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, Empty, Field, Input, Select, Spinner, Textarea } from "@/components/ui";
import { api, post, put } from "@/lib/api";

type Res = { id: string; kind: string; title: string; body: string; url: string | null; pinned: boolean; audience: string; position: number; published: boolean; file: { filename: string } | null };
const KINDS = ["introduction", "instructions", "document", "video", "faq", "announcement", "external_workspace", "working_policy", "payment_policy"];
const blank = { kind: "instructions", title: "", body: "", url: "", audience: "team", position: 0, published: true, pinned: false };

function PaymentPolicy({ projectId }: { projectId: string }) {
  const q = useQuery({ queryKey: ["project", projectId], queryFn: () => api<{ payment_frequency: string; monthly_cutoff_day: number }>(`/ops/projects/${projectId}`) });
  const [f, setF] = useState<{ payment_frequency: string; monthly_cutoff_day: number } | null>(null);
  const v = f ?? (q.data ? { payment_frequency: q.data.payment_frequency, monthly_cutoff_day: q.data.monthly_cutoff_day } : null);
  const save = useMutation({ mutationFn: () => put(`/ops/projects/${projectId}/payment-policy`, v), onSuccess: () => toast.success("Payment policy saved; applies to work recorded from now on"), onError: (e) => toast.error((e as Error).message) });
  if (!v) return null;
  return (
    <Card className="flex flex-wrap items-end gap-3 lg:col-span-2">
      <p className="mr-auto font-semibold">Payment policy</p>
      <Field label="Frequency" htmlFor="pf"><Select id="pf" value={v.payment_frequency} onChange={(e) => setF({ ...v, payment_frequency: e.target.value })}><option value="weekly">Weekly</option><option value="monthly">Monthly</option><option value="on_acceptance">On acceptance (each approved record)</option></Select></Field>
      {v.payment_frequency === "monthly" && <Field label="Monthly cutoff day" htmlFor="pc"><Input id="pc" type="number" min={1} max={28} value={v.monthly_cutoff_day} onChange={(e) => setF({ ...v, monthly_cutoff_day: Number(e.target.value) })} /></Field>}
      <Button size="sm" loading={save.isPending} onClick={() => save.mutate()}>Save</Button>
    </Card>
  );
}

export function HubEditor({ projectId }: { projectId: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["ops-hub", projectId], queryFn: () => api<Res[]>(`/ops/projects/${projectId}/hub`) });
  const [f, setF] = useState(blank);
  const [editing, setEditing] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [uploadFor, setUploadFor] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["ops-hub", projectId] });
  const save = useMutation({
    mutationFn: () => { const body = { ...f, url: f.url || null }; return editing ? put(`/ops/hub-resources/${editing}`, body) : post(`/ops/projects/${projectId}/hub`, body); },
    onSuccess: () => { refresh(); setF(blank); setEditing(null); toast.success("Saved"); },
    onError: (e) => toast.error((e as Error).message),
  });
  const upload = useMutation({
    mutationFn: ({ id, file }: { id: string; file: File }) => { const fd = new FormData(); fd.append("file", file); return api(`/ops/hub-resources/${id}/file`, { method: "POST", form: fd }); },
    onSuccess: () => { refresh(); toast.success("File attached"); },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <div className="grid gap-6 lg:grid-cols-[340px_minmax(0,1fr)]">
      <PaymentPolicy projectId={projectId} />
      <Card className="h-fit space-y-3">
        <p className="font-semibold">{editing ? "Edit resource" : "Add to the Project Hub"}</p>
        <Field label="Type" htmlFor="hk"><Select id="hk" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{KINDS.map((k) => <option key={k} value={k}>{k.replace("_", " ")}</option>)}</Select></Field>
        <Field label="Title" htmlFor="ht"><Input id="ht" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
        <Field label={f.kind === "faq" ? "Answer" : "Text"} htmlFor="hb"><Textarea id="hb" rows={4} value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} /></Field>
        {["video", "external_workspace", "document", "instructions"].includes(f.kind) && <Field label="Link (https)" htmlFor="hu"><Input id="hu" value={f.url} onChange={(e) => setF({ ...f, url: e.target.value })} placeholder="https://" /></Field>}
        <Field label="Who sees it" htmlFor="ha"><Select id="ha" value={f.audience} onChange={(e) => setF({ ...f, audience: e.target.value })}><option value="team">Assigned team</option><option value="invitees">Team and invited experts</option></Select></Field>
        <div className="flex gap-4 text-sm">
          <label className="flex items-center gap-1"><input type="checkbox" checked={f.published} onChange={(e) => setF({ ...f, published: e.target.checked })} /> Published</label>
          <label className="flex items-center gap-1"><input type="checkbox" checked={f.pinned} onChange={(e) => setF({ ...f, pinned: e.target.checked })} /> Pinned</label>
        </div>
        <div className="flex gap-2">
          <Button disabled={f.title.trim().length < 2} loading={save.isPending} onClick={() => save.mutate()}>{editing ? "Save" : "Add"}</Button>
          {editing && <Button variant="ghost" onClick={() => { setEditing(null); setF(blank); }}>Cancel</Button>}
        </div>
        {f.kind === "announcement" && !editing && <p className="text-xs text-muted">Publishing an announcement notifies its audience.</p>}
      </Card>
      <div className="space-y-2">
        <input ref={fileRef} type="file" hidden accept=".pdf,.docx,.xlsx,.pptx,.csv,.txt,.md" onChange={(e) => { const file = e.target.files?.[0]; if (file && uploadFor) upload.mutate({ id: uploadFor, file }); e.target.value = ""; }} />
        {q.isLoading ? <Spinner /> : !q.data?.length ? <Empty title="The hub is empty">Add an introduction, instructions, documents, FAQs and policies.</Empty> :
          q.data.map((r) => (
            <Card key={r.id} className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0"><p className="font-medium">{r.title} <Badge>{r.kind.replace("_", " ")}</Badge> {r.audience === "invitees" && <Badge tone="info">Invitees too</Badge>} {!r.published && <Badge>Draft</Badge>}</p>
                {r.body && <p className="line-clamp-2 text-sm text-muted">{r.body}</p>}
                {r.url && <p className="truncate text-xs text-primary">{r.url}</p>}
                {r.file && <p className="text-xs">📎 {r.file.filename}</p>}</div>
              <div className="flex gap-1">
                {r.kind === "document" && <Button size="sm" variant="secondary" loading={upload.isPending && uploadFor === r.id} onClick={() => { setUploadFor(r.id); fileRef.current?.click(); }}>{r.file ? "Replace file" : "Attach file"}</Button>}
                <Button size="sm" variant="ghost" onClick={() => { setEditing(r.id); setF({ kind: r.kind, title: r.title, body: r.body, url: r.url ?? "", audience: r.audience, position: r.position, published: r.published, pinned: r.pinned }); }}>Edit</Button>
              </div>
            </Card>
          ))}
      </div>
    </div>
  );
}
