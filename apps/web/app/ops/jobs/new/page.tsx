"use client";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { AssessmentPicker } from "@/components/assessment-picker";
import { InterviewPicker } from "@/components/interview-picker";
import { JdEditor } from "@/components/jd-editor";
import { Button, Card, ErrorBox, Field, Input, PageHeader, Select, TagInput, Textarea } from "@/components/ui";
import { post, put } from "@/lib/api";
import { usePools, useProjects } from "@/lib/ops-queries";
import type { Job, JobDetails } from "@/lib/types";

export default function NewJob() {
  const router = useRouter();
  const qc = useQueryClient();
  const { data: projects } = useProjects();
  const { data: pools } = usePools();
  const [f, setF] = useState({
    job_type: "evergreen", project_id: "", pool_id: "", title: "", summary: "", description: "", domain: "",
    pay_min: "", pay_max: "", pay_unit: "hour", currency: "USD", location: "Remote", weekly_hours: "",
    requirements: [] as string[], skills: [] as string[], assessment_version_ids: [] as string[], visibility: "public",
    interview_version_ids: [] as string[], details: {} as JobDetails,
  });
  const set = (p: Partial<typeof f>) => setF({ ...f, ...p });
  const createdId = useRef<string | null>(null);
  const create = useMutation({
    mutationFn: async (publish: boolean) => {
      const body = {
        ...f, project_id: f.job_type === "project" ? f.project_id || null : null, pool_id: f.pool_id || null,
        domain: f.domain || null, weekly_hours: f.weekly_hours || null,
        pay_min: f.pay_min ? Number(f.pay_min) : null, pay_max: f.pay_max ? Number(f.pay_max) : null,
      };
      // If an earlier attempt already created the job (e.g. publish was refused because the AI draft
      // is unreviewed), update and retry that same job instead of creating a duplicate.
      const job = createdId.current ? await put<Job>(`/ops/jobs/${createdId.current}`, body) : await post<Job>("/ops/jobs", body);
      createdId.current = job.id;
      if (publish && job.status !== "published") await post(`/ops/jobs/${job.id}/publish`);  // a retry may find it already live
      return job;
    },
    onSuccess: (job) => { qc.invalidateQueries(); router.push(`/ops/jobs/${job.id}`); },
  });

  return (
    <>
      <PageHeader title="New job" subtitle="Jobs can staff a specific project, or be evergreen listings that grow the talent pool." />
      <form className="space-y-6" onSubmit={(e) => { e.preventDefault(); create.mutate(true); }}>
        <Card className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Type" htmlFor="type">
              <Select id="type" value={f.job_type} onChange={(e) => set({ job_type: e.target.value })}>
                <option value="evergreen">Evergreen – build the talent pool</option>
                <option value="project">Project – staff a specific project</option>
              </Select>
            </Field>
            {f.job_type === "project" ? (
              <Field label="Project" htmlFor="project">
                <Select id="project" required value={f.project_id} onChange={(e) => {
                  // A task-based project's jobs default to per-task pay (ops can still change it below).
                  const basis = projects?.find((p) => p.id === e.target.value)?.pay_basis;
                  set({ project_id: e.target.value, ...(basis ? { pay_unit: basis } : {}) });
                }}>
                  <option value="">Choose a project…</option>
                  {projects?.filter((p) => p.status === "open").map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </Select>
              </Field>
            ) : (
              <Field label="Add accepted experts to pool (optional)" htmlFor="pool">
                <Select id="pool" value={f.pool_id} onChange={(e) => set({ pool_id: e.target.value })}>
                  <option value="">No named pool</option>
                  {pools?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </Select>
              </Field>
            )}
          </div>
          <Field label="Title" htmlFor="title"><Input id="title" required minLength={3} value={f.title} onChange={(e) => set({ title: e.target.value })} /></Field>
          <Field label="One-line summary" htmlFor="summary"><Input id="summary" value={f.summary} onChange={(e) => set({ summary: e.target.value })} /></Field>
          <Field label="Description" htmlFor="desc"><Textarea id="desc" rows={5} value={f.description} onChange={(e) => set({ description: e.target.value })} /></Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Skills" htmlFor="skills" hint="Press Enter after each"><TagInput id="skills" value={f.skills} onChange={(skills) => set({ skills })} placeholder="e.g. Python" /></Field>
            <Field label="Domain" htmlFor="domain"><Input id="domain" placeholder="e.g. Medicine" value={f.domain} onChange={(e) => set({ domain: e.target.value })} /></Field>
          </div>
          <Field label="Requirements" htmlFor="reqs" hint="Press Enter after each"><TagInput id="reqs" value={f.requirements} onChange={(requirements) => set({ requirements })} placeholder="e.g. 3+ years clinical practice" /></Field>
        </Card>
        <Card className="space-y-3">
          <h2 className="font-semibold">Structured job description</h2>
          <JdEditor value={f.details} onChange={(details) => set({ details })}
            draftInput={() => ({ ...f, pay_min: f.pay_min ? Number(f.pay_min) : null, pay_max: f.pay_max ? Number(f.pay_max) : null, weekly_hours: f.weekly_hours || null, domain: f.domain || null })} />
        </Card>
        <Card className="space-y-4">
          <h2 className="font-semibold">Pay and hours</h2>
          <div className="grid gap-4 sm:grid-cols-5">
            <Field label="Min" htmlFor="min"><Input id="min" type="number" min={0} value={f.pay_min} onChange={(e) => set({ pay_min: e.target.value })} /></Field>
            <Field label="Max" htmlFor="max"><Input id="max" type="number" min={0} value={f.pay_max} onChange={(e) => set({ pay_max: e.target.value })} /></Field>
            <Field label="Per" htmlFor="unit"><Select id="unit" value={f.pay_unit} onChange={(e) => set({ pay_unit: e.target.value })}><option>hour</option><option>task</option><option>week</option><option>month</option></Select></Field>
            <Field label="Currency" htmlFor="cur"><Select id="cur" value={f.currency} onChange={(e) => set({ currency: e.target.value })}><option>USD</option><option>GBP</option><option>EUR</option></Select></Field>
            <Field label="Hours" htmlFor="hours"><Input id="hours" placeholder="10–20 h/week" value={f.weekly_hours} onChange={(e) => set({ weekly_hours: e.target.value })} /></Field>
            <Field label="Who can see it" htmlFor="vis" hint="Enforced by the server. Links never widen access.">
              <Select id="vis" value={f.visibility} onChange={(e) => set({ visibility: e.target.value })}>
                <option value="public">Public: anyone</option>
                <option value="internal">Internal: existing experts and invitees</option>
                <option value="invite_only">Invite only</option>
              </Select>
            </Field>
          </div>
        </Card>
        <Card className="space-y-3">
          <h2 className="font-semibold">Assessment steps</h2>
          <p className="text-sm text-muted">Experts who already passed the same assessment version skip that step.</p>
          <AssessmentPicker value={f.assessment_version_ids} onChange={(assessment_version_ids) => set({ assessment_version_ids })} />
        </Card>
        <Card className="space-y-3">
          <h2 className="font-semibold">Required interviews</h2>
          <p className="text-sm text-muted">Separate from quizzes and written assessments. A human-approved pass of the same version is reused.</p>
          <InterviewPicker value={f.interview_version_ids} onChange={(interview_version_ids) => set({ interview_version_ids })} />
        </Card>
        <ErrorBox error={create.error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" loading={create.isPending} onClick={() => create.mutate(false)} disabled={!f.title}>Save draft</Button>
          <Button type="submit" loading={create.isPending}>Publish job</Button>
        </div>
      </form>
    </>
  );
}
