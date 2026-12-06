"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use } from "react";
import { StepRow } from "@/components/step-runner";
import { Button, Card, ErrorBox, LinkButton, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api, post } from "@/lib/api";
import { date } from "@/lib/format";
import type { Application } from "@/lib/types";

const NEXT: Record<string, string> = {
  assessing: "Complete the assessment steps below.",
  under_review: "All steps are done. Our team is reviewing your application.",
  accepted: "You've been accepted. Check onboarding for your offer and next steps.",
  rejected: "This application is closed.",
  withdrawn: "You withdrew this application.",
};

export default function ApplicationPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const { data: app, isLoading, error } = useQuery({ queryKey: ["application", id], queryFn: () => api<Application>(`/me/applications/${id}`), refetchInterval: 4000 });
  const withdraw = useMutation({ mutationFn: () => post(`/me/applications/${id}/withdraw`), onSuccess: () => qc.invalidateQueries() });
  if (isLoading) return <Spinner />;
  if (!app) return <ErrorBox error={error} />;
  return (
    <>
      <PageHeader title={app.job_title} subtitle={<>Applied {date(app.submitted_at)} · <Link className="text-primary" href={`/expert/jobs/${app.job_id}`}>View job</Link></>}
        actions={<StatusBadge status={app.status} />} />
      <Card className="mb-6">
        <p className="text-sm">{NEXT[app.status] ?? ""}</p>
        {app.status === "rejected" && app.decision_reason && <p className="mt-1 text-sm text-muted">Reason: {app.decision_reason}</p>}
        {app.status === "accepted" && <LinkButton className="mt-3" href="/expert/onboarding" size="sm">Go to onboarding</LinkButton>}
      </Card>
      <h2 className="mb-3 font-semibold">Assessment steps</h2>
      {app.steps.length === 0 ? <p className="text-sm text-muted">This job has no assessment steps.</p> : (
        <div className="space-y-3">{app.steps.map((s) => <StepRow key={s.requirement_id} step={s} canStart={app.status === "assessing" || (app.status === "under_review" && s.status === "expired")} />)}</div>
      )}
      {["submitted", "assessing", "under_review"].includes(app.status) && (
        <div className="mt-8">
          <Button variant="ghost" size="sm" loading={withdraw.isPending} onClick={() => confirm("Withdraw this application?") && withdraw.mutate()}>Withdraw application</Button>
        </div>
      )}
    </>
  );
}
