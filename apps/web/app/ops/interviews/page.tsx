"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Card, Empty, Field, Input, PageHeader, Select, Spinner, StatusBadge } from "@/components/ui";
import { api, post } from "@/lib/api";
import type { LibraryRow } from "@/lib/interviews";

type S = { id: string; expert_name: string; template: string; status: string; outcome: string | null; version?: number | null; source?: string; attempt_no?: number; finalised_by?: string | null };
type Talent = { id: string; full_name: string; headline: string | null };

export default function OpsInterviews() {
  const qc = useQueryClient();
  const lib = useQuery({ queryKey: ["interview-library"], queryFn: () => api<LibraryRow[]>("/ops/interview-library") });
  const published = (lib.data ?? []).filter((d) => d.latest);
  const list = useQuery({ queryKey: ["interviews"], queryFn: () => api<S[]>("/ops/interviews") });
  const [inv, setInv] = useState({ version_id: "", search: "", expert_id: "" });
  const people = useQuery({ queryKey: ["talent-search", inv.search], enabled: inv.search.length >= 2,
    queryFn: () => api<Talent[]>(`/ops/talent?q=${encodeURIComponent(inv.search)}`) });
  const found: Talent[] = people.data ?? [];
  const invite = useMutation({
    mutationFn: () => post("/ops/interviews", { version_id: inv.version_id, expert_id: inv.expert_id }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["interviews"] }); toast.success("Interview sent"); }, onError: (e) => toast.error((e as Error).message),
  });
  return (
    <>
      <PageHeader title="Interviews" subtitle="Asynchronous interviews. AI suggestions score written answers on separate dimensions; a person decides." />
      <div className="mb-6 grid gap-4 lg:grid-cols-2">
        <Card className="space-y-2">
          <p className="font-semibold">Interview library</p>
          <p className="text-sm text-muted">{published.length} published interview(s). Build, version and preview interviews, and choose which jobs and projects require them.</p>
          <Link className="text-sm font-medium text-primary hover:underline" href="/ops/interview-library">Open the interview library</Link>
        </Card>
        <Card className="space-y-2">
          <p className="font-semibold">Invite an expert</p>
          <Field label="Interview" htmlFor="it"><Select id="it" value={inv.version_id} onChange={(e) => setInv({ ...inv, version_id: e.target.value })}><option value="">Choose…</option>{published.map((d) => <option key={d.id} value={d.latest!.id}>{d.name} (v{d.latest!.version}{d.latest!.duration_minutes ? `, ${d.latest!.duration_minutes} min` : ""})</option>)}</Select></Field>
          <Field label="Find expert" htmlFor="is"><Input id="is" value={inv.search} onChange={(e) => setInv({ ...inv, search: e.target.value, expert_id: "" })} placeholder="Name or skill" /></Field>
          {found.slice(0, 6).map((p) => <label key={p.id} className="flex items-center gap-2 text-sm"><input type="radio" name="iv" checked={inv.expert_id === p.id} onChange={() => setInv({ ...inv, expert_id: p.id })} />{p.full_name}{p.headline ? <span className="text-muted"> · {p.headline}</span> : null}</label>)}
          <Button size="sm" disabled={!inv.version_id || !inv.expert_id} loading={invite.isPending} onClick={() => invite.mutate()}>Send interview</Button>
        </Card>
      </div>
      {list.isLoading ? <Spinner /> : !list.data?.length ? <Empty title="No interviews yet" /> : (
        <div className="space-y-2">{list.data.map((s) => (
          <Link key={s.id} href={`/ops/interviews/${s.id}`}><Card className="flex items-center justify-between hover:border-primary"><span><span className="font-medium">{s.expert_name}</span> · {s.template}{s.version ? ` v${s.version}` : ""}{s.attempt_no && s.attempt_no > 1 ? ` · attempt ${s.attempt_no}` : ""}{s.finalised_by === "deadline" ? " · finalised at deadline" : ""}</span><span className="flex gap-2"><StatusBadge status={s.status} />{s.outcome && <StatusBadge status={s.outcome} />}</span></Card></Link>
        ))}</div>
      )}
    </>
  );
}
