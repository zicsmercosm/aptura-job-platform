"use client";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Circle, FileSignature, IdCard, Mail } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, ErrorBox, Field, Input, LinkButton, PageHeader, Select, Spinner, StatusBadge } from "@/components/ui";
import { api, post } from "@/lib/api";
import { date } from "@/lib/format";
import { useOnboarding } from "@/lib/expert-queries";

function StepCard({ done, icon: Icon, title, status, children }: { done: boolean; icon: typeof Mail; title: string; status: React.ReactNode; children?: React.ReactNode }) {
  return (
    <Card>
      <div className="flex items-start gap-4">
        <div className="mt-0.5">{done ? <CheckCircle2 className="size-6 text-success" /> : <Circle className="size-6 text-muted" />}</div>
        <div className="flex-1">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 font-semibold"><Icon className="size-4 text-muted" />{title}</h2>
            {status}
          </div>
          {children && <div className="mt-3">{children}</div>}
        </div>
      </div>
    </Card>
  );
}

export default function Onboarding() {
  const { data: o, isLoading } = useOnboarding();
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries();
  const respond = useMutation({ mutationFn: ({ id, accept }: { id: string; accept: boolean }) => post(`/me/offers/${id}/respond`, { accept }), onSuccess: refresh });
  const fileRef = useRef<HTMLInputElement>(null);
  const [docType, setDocType] = useState("passport");
  const uploadId = useMutation({
    mutationFn: (file: File) => { const f = new FormData(); f.append("file", file); f.append("document_type", docType); return api("/me/identity", { method: "POST", form: f }); },
    onSuccess: () => { toast.success("Document submitted for review"); refresh(); },
  });
  const [typedName, setTypedName] = useState("");
  const [consent, setConsent] = useState(false);
  const sign = useMutation({
    mutationFn: () => post("/me/contracts/sign", { template_id: o!.msa.template!.id, typed_name: typedName, consent }),
    onSuccess: () => { toast.success("Agreement signed"); refresh(); },
  });
  if (isLoading || !o) return <Spinner />;

  const sent = o.offers.find((x) => x.status === "sent");
  const accepted = o.offers.find((x) => x.status === "accepted");
  const offerDone = o.offer === "accepted";

  return (
    <>
      <PageHeader title="Onboarding" subtitle="Done once. Your verified identity and signed agreement carry over to every project."
        actions={o.ready ? <Badge tone="success">Ready for projects</Badge> : <Badge tone="warning">{o.blockers.length} step(s) left</Badge>} />
      {!o.has_accepted_application && o.offers.length === 0 && (
        <Card className="mb-4 text-sm text-muted">Onboarding opens once our team accepts one of your applications. <LinkButton href="/expert/jobs" size="sm" variant="ghost">Find work</LinkButton></Card>
      )}
      <div className="space-y-4">
        <StepCard done={offerDone} icon={Mail} title="1. Accept your offer" status={<StatusBadge status={o.offer} />}>
          {sent && (
            <div className="rounded-lg border border-border p-4 text-sm">
              <p className="font-medium">{sent.rate ? `${sent.currency} ${sent.rate} per ${sent.rate_unit}` : "Platform admission offer"}</p>
              {sent.terms && <p className="mt-1 whitespace-pre-line text-muted">{sent.terms}</p>}
              <p className="mt-1 text-xs text-muted">Expires {date(sent.expires_at)}. Accepting qualifies you for project work; it doesn&apos;t guarantee a specific engagement.</p>
              <div className="mt-3 flex gap-2">
                <Button size="sm" loading={respond.isPending} onClick={() => respond.mutate({ id: sent.id, accept: true })}>Accept offer</Button>
                <Button size="sm" variant="secondary" onClick={() => respond.mutate({ id: sent.id, accept: false })}>Decline</Button>
              </div>
              <ErrorBox error={respond.error} />
            </div>
          )}
          {accepted && <p className="text-sm text-muted">Accepted {date(accepted.created_at)}{accepted.rate ? ` · ${accepted.currency} ${accepted.rate}/${accepted.rate_unit}` : ""}</p>}
          {!sent && !accepted && <p className="text-sm text-muted">Waiting for an offer from our team.</p>}
        </StepCard>

        <StepCard done={o.identity.status === "verified"} icon={IdCard} title="2. Verify your identity" status={<StatusBadge status={o.identity.status} />}>
          <p className="mb-3 text-xs text-muted">{o.identity.provider_label}. Use a synthetic or sample document for this demo.</p>
          {o.identity.status === "rejected" && <p className="mb-3 text-sm text-danger">Rejected: {o.identity.reason}. Please upload a new document.</p>}
          {o.identity.status === "pending" && <p className="text-sm">Your document is waiting for review. We&apos;ll notify you.</p>}
          {["none", "rejected", "expired"].includes(o.identity.status) && (
            offerDone ? (
              <div className="flex flex-wrap items-end gap-2">
                <Field label="Document type" htmlFor="doctype">
                  <Select id="doctype" value={docType} onChange={(e) => setDocType(e.target.value)} className="w-48">
                    <option value="passport">Passport</option><option value="national_id">National ID</option><option value="driving_licence">Driving licence</option>
                  </Select>
                </Field>
                <input ref={fileRef} type="file" accept=".pdf,.png,.jpg,.jpeg" className="hidden" aria-label="ID document" data-testid="id-input"
                  onChange={(e) => { const f = e.target.files?.[0]; if (f) uploadId.mutate(f); e.target.value = ""; }} />
                <Button loading={uploadId.isPending} onClick={() => fileRef.current?.click()}>Upload document</Button>
              </div>
            ) : <p className="text-sm text-muted">Available after you accept your offer.</p>
          )}
          <ErrorBox error={uploadId.error} />
        </StepCard>

        <StepCard done={o.msa.status === "signed"} icon={FileSignature} title="3. Sign the Master Services Agreement" status={<StatusBadge status={o.msa.status} />}>
          {o.msa.status === "signed" ? <p className="text-sm text-muted">Signed: {o.msa.template?.name} v{o.msa.template?.version}</p> : !o.msa.template ? <p className="text-sm text-muted">No agreement published yet.</p> : !offerDone ? (
            <p className="text-sm text-muted">Available after you accept your offer.</p>
          ) : (
            <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); sign.mutate(); }}>
              {o.msa.status === "outdated" && <p className="text-sm text-warning">The agreement has been updated. Please review and sign the new version.</p>}
              <div className="max-h-72 overflow-y-auto whitespace-pre-line rounded-lg border border-border bg-surface-2 p-4 text-sm leading-relaxed">
                <p className="mb-2 font-semibold">{o.msa.template.name} (version {o.msa.template.version})</p>{o.msa.template.body}
              </div>
              <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={consent} onChange={(e) => setConsent(e.target.checked)} />{o.msa.consent_text}</label>
              <Field label="Type your full name to sign" htmlFor="sig" hint={`As on your profile: ${o.msa.full_name}`}>
                <Input id="sig" value={typedName} onChange={(e) => setTypedName(e.target.value)} className="max-w-sm font-serif italic" />
              </Field>
              <ErrorBox error={sign.error} />
              <Button type="submit" loading={sign.isPending} disabled={!consent || !typedName.trim()}>Sign agreement</Button>
            </form>
          )}
        </StepCard>
      </div>
    </>
  );
}
