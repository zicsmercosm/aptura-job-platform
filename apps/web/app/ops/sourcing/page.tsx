"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { FunnelTable, LinkList, type Funnel, type LinkRow } from "@/components/sourcing-panel";
import { Button, Card, ErrorBox, Field, Input, PageHeader, Select, Spinner } from "@/components/ui";
import { api, post } from "@/lib/api";

export default function SourcingPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["sourcing"], queryFn: () => api<{ funnel: Funnel; links: LinkRow[] }>("/ops/sourcing"), refetchInterval: 15_000 });
  const [f, setF] = useState({ channel: "agency", label: "", agency_name: "" });
  const create = useMutation({
    mutationFn: () => post("/ops/campaign-links", { job_id: null, channel: f.channel, label: f.label, agency_name: f.agency_name || null }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["sourcing"] }); setF({ channel: "agency", label: "", agency_name: "" }); toast.success("Sign-up link created"); },
    onError: (e) => toast.error((e as Error).message),
  });
  const deactivate = useMutation({ mutationFn: (id: string) => post(`/ops/campaign-links/${id}/deactivate`), onSuccess: () => qc.invalidateQueries({ queryKey: ["sourcing"] }) });
  return (
    <>
      <PageHeader title="Sourcing" subtitle="Where experts come from: inbound, outbound invitations, referrals and agencies. No external ATS or agency integration." />
      {q.isError ? <ErrorBox error={q.error} /> : q.isLoading || !q.data ? <Spinner /> : (
        <div className="space-y-6">
          <Card><p className="mb-2 font-semibold">All jobs</p><FunnelTable f={q.data.funnel} /></Card>
          <Card className="space-y-3">
            <p className="font-semibold">General sign-up links</p>
            <div className="grid gap-2 sm:grid-cols-4">
              <Field label="Channel" htmlFor="c"><Select id="c" value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })}><option value="agency">Agency</option><option value="inbound">Campaign</option><option value="outbound">Outbound</option></Select></Field>
              <Field label="Label" htmlFor="l"><Input id="l" value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} /></Field>
              {f.channel === "agency" && <Field label="Agency" htmlFor="a"><Input id="a" value={f.agency_name} onChange={(e) => setF({ ...f, agency_name: e.target.value })} /></Field>}
              <div className="self-end"><Button size="sm" disabled={f.label.trim().length < 2} loading={create.isPending} onClick={() => create.mutate()}>Create</Button></div>
            </div>
            <LinkList links={q.data.links} onDeactivate={(id) => deactivate.mutate(id)} />
          </Card>
        </div>
      )}
    </>
  );
}
