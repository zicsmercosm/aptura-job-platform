"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { OfferModal } from "@/components/offer-modal";
import { ReasonModal } from "@/components/reason-modal";
import { Badge, Button, Card, Empty, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api, post } from "@/lib/api";

type Row = {
  expert_id: string; name: string; headline: string | null; stage: "offer" | "identity" | "msa" | "ready"; ready: boolean;
  offer: string; identity: string; msa: string;
  pending_identity: { id: string; document_id: string; document_type: string } | null;
  blockers: { code: string; message: string }[];
};

const STAGES: { key: Row["stage"]; title: string; hint: string }[] = [
  { key: "offer", title: "Offer", hint: "Waiting for an offer to be sent or accepted" },
  { key: "identity", title: "Identity", hint: "ID to upload or verify" },
  { key: "msa", title: "Contract", hint: "MSA to sign" },
  { key: "ready", title: "Ready to staff", hint: "Fully onboarded" },
];

export default function Onboarding() {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["onboarding"], queryFn: () => api<Row[]>("/ops/onboarding"), refetchInterval: 4000 });
  const [offerFor, setOfferFor] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState<Row | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["onboarding"] });
  const reviewId = useMutation({
    mutationFn: ({ id, verify, reason }: { id: string; verify: boolean; reason?: string }) => post(`/ops/identity/${id}/review`, { verify, reason }),
    onSuccess: (_, v) => { toast.success(v.verify ? "Identity verified" : "Identity rejected, expert asked to re-upload"); setRejecting(null); refresh(); },
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <>
      <PageHeader title="Onboarding" subtitle="Everyone accepted into the pool, grouped by what they're waiting on." />
      {isLoading ? <Spinner /> : !data?.length ? <Empty title="Nobody in onboarding">Accept an applicant to start their onboarding.</Empty> : (
        <div className="grid gap-4 lg:grid-cols-4">
          {STAGES.map((st) => {
            const rows = data.filter((r) => r.stage === st.key);
            return (
              <div key={st.key} className="rounded-xl border border-border bg-surface-2/40 p-3">
                <div className="mb-3 flex items-center justify-between"><h2 className="font-semibold">{st.title}</h2><Badge>{rows.length}</Badge></div>
                <p className="mb-3 text-xs text-muted">{st.hint}</p>
                <div className="space-y-3">
                  {rows.map((r) => (
                    <Card key={r.expert_id} className="space-y-2 p-3" data-testid="onboarding-card">
                      <Link href={`/ops/experts/${r.expert_id}`} className="font-medium hover:text-primary">{r.name}</Link>
                      {r.headline && <p className="text-xs text-muted">{r.headline}</p>}
                      <div className="flex flex-wrap gap-1 text-xs"><StatusBadge status={r.offer} /><StatusBadge status={r.identity} /><StatusBadge status={r.msa} /></div>
                      {r.blockers.length > 0 && <ul className="ml-4 list-disc text-xs text-muted">{r.blockers.map((b) => <li key={b.code}>{b.message}</li>)}</ul>}
                      {st.key === "offer" && ["none", "declined", "expired", "withdrawn"].includes(r.offer) && <Button size="sm" onClick={() => setOfferFor(r.expert_id)}>Send offer</Button>}
                      {r.pending_identity && (
                        <div className="space-y-2 border-t border-border pt-2">
                          <a className="text-sm text-primary hover:underline" href={`/api/v1/documents/${r.pending_identity.document_id}/download`} target="_blank" rel="noreferrer">View {r.pending_identity.document_type.replaceAll("_", " ")}</a>
                          <div className="flex gap-2">
                            <Button size="sm" variant="success" loading={reviewId.isPending} onClick={() => reviewId.mutate({ id: r.pending_identity!.id, verify: true })} data-testid="verify-id">Verify</Button>
                            <Button size="sm" variant="danger" onClick={() => setRejecting(r)}>Reject</Button>
                          </div>
                        </div>
                      )}
                    </Card>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}
      {offerFor && <OfferModal open onClose={() => setOfferFor(null)} expertId={offerFor} onSent={refresh} />}
      <ReasonModal open={!!rejecting} title={`Reject ID for ${rejecting?.name ?? ""}`} confirm="Reject document" label="Reason shown to the expert"
        loading={reviewId.isPending} onClose={() => setRejecting(null)} onConfirm={(reason) => rejecting?.pending_identity && reviewId.mutate({ id: rejecting.pending_identity.id, verify: false, reason })} />
    </>
  );
}
