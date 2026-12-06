"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Card, Empty, Field, Input, PageHeader, Select, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";

type T = { id: string; name: string; questions: { id: string; prompt: string }[] };
type S = { id: string; expert_name: string; template: string; status: string; outcome: string | null };
type Talent = { id: string; full_name: string; headline: string | null };

export default function OpsInterviews() {
  const qc = useQueryClient();
  const tpls = useQuery({ queryKey: ["interview-templates"], queryFn: () => api<T[]>("/ops/interview-templates") });
  const list = useQuery({ queryKey: ["interviews"], queryFn: () => api<S[]>("/ops/interviews") });
  const [name, setName] = useState("");
  const [qs, setQs] = useState("");
  const [inv, setInv] = useState({ template_id: "", search: "", expert_id: "" });
  const people = useQuery({ queryKey: ["talent-search", inv.search], enabled: inv.search.length >= 2,
    queryFn: () => api<Talent[]>(`/ops/talent?q=${encodeURIComponent(inv.search)}`) });
  const found: Talent[] = people.data ?? [];
  const create = useMutation({
    mutationFn: () => post("/ops/interview-templates", { name, questions: qs.split("\n").map((p) => p.trim()).filter(Boolean).map((prompt, i) => ({ id: `q${i + 1}`, prompt })) }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["interview-templates"] }); setName(""); setQs(""); toast.success("Template created"); }, onError: (e) => toast.error((e as Error).message),
  });
  const invite = useMutation({
    mutationFn: () => post("/ops/interviews", { template_id: inv.template_id, expert_id: inv.expert_id }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["interviews"] }); toast.success("Interview sent"); }, onError: (e) => toast.error((e as Error).message),
  });
  return (
    <>
      <PageHeader title="Interviews" subtitle="Asynchronous interviews. AI suggestions score written answers on separate dimensions; a person decides." />
      <div className="mb-6 grid gap-4 lg:grid-cols-2">
        <Card className="space-y-2">
          <p className="font-semibold">New template</p>
          <Field label="Name" htmlFor="tn"><Input id="tn" value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Questions (one per line)" htmlFor="tq"><Textarea id="tq" rows={4} value={qs} onChange={(e) => setQs(e.target.value)} /></Field>
          <Button size="sm" disabled={name.length < 3 || !qs.trim()} loading={create.isPending} onClick={() => create.mutate()}>Create</Button>
        </Card>
        <Card className="space-y-2">
          <p className="font-semibold">Invite an expert</p>
          <Field label="Template" htmlFor="it"><Select id="it" value={inv.template_id} onChange={(e) => setInv({ ...inv, template_id: e.target.value })}><option value="">Choose…</option>{tpls.data?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select></Field>
          <Field label="Find expert" htmlFor="is"><Input id="is" value={inv.search} onChange={(e) => setInv({ ...inv, search: e.target.value, expert_id: "" })} placeholder="Name or skill" /></Field>
          {found.slice(0, 6).map((p) => <label key={p.id} className="flex items-center gap-2 text-sm"><input type="radio" name="iv" checked={inv.expert_id === p.id} onChange={() => setInv({ ...inv, expert_id: p.id })} />{p.full_name}{p.headline ? <span className="text-muted"> · {p.headline}</span> : null}</label>)}
          <Button size="sm" disabled={!inv.template_id || !inv.expert_id} loading={invite.isPending} onClick={() => invite.mutate()}>Send interview</Button>
        </Card>
      </div>
      {list.isLoading ? <Spinner /> : !list.data?.length ? <Empty title="No interviews yet" /> : (
        <div className="space-y-2">{list.data.map((s) => (
          <Link key={s.id} href={`/ops/interviews/${s.id}`}><Card className="flex items-center justify-between hover:border-primary"><span><span className="font-medium">{s.expert_name}</span> · {s.template}</span><span className="flex gap-2"><StatusBadge status={s.status} />{s.outcome && <StatusBadge status={s.outcome} />}</span></Card></Link>
        ))}</div>
      )}
    </>
  );
}
