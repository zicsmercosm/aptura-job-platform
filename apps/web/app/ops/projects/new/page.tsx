"use client";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { AssessmentPicker } from "@/components/assessment-picker";
import { InterviewPicker } from "@/components/interview-picker";
import { Button, Card, ErrorBox, Field, Input, PageHeader, Select, TagInput, Textarea } from "@/components/ui";
import { post } from "@/lib/api";
import type { Project } from "@/lib/types";

export default function NewProject() {
  const router = useRouter();
  const qc = useQueryClient();
  const [f, setF] = useState({
    name: "", client_name: "", description: "", capacity: "5", mandatory_skills: [] as string[], preferred_skills: [] as string[],
    domains: [] as string[], min_years_experience: "", default_rate: "", currency: "USD", weekly_hours: "", start_date: "", end_date: "",
    pay_basis: "hour" as "hour" | "task", min_minutes_per_task: "", max_minutes_per_task: "",
    assessment_version_ids: [] as string[], interview_version_ids: [] as string[],
  });
  const set = (p: Partial<typeof f>) => setF({ ...f, ...p });
  const create = useMutation({
    mutationFn: () => post<Project>("/ops/projects", {
      ...f, client_name: f.client_name || null, capacity: Number(f.capacity),
      min_years_experience: f.min_years_experience ? Number(f.min_years_experience) : null,
      default_rate: f.default_rate ? Number(f.default_rate) : null, weekly_hours: f.weekly_hours ? Number(f.weekly_hours) : null,
      start_date: f.start_date || null, end_date: f.end_date || null,
      min_minutes_per_task: f.pay_basis === "task" && f.min_minutes_per_task ? Number(f.min_minutes_per_task) : null,
      max_minutes_per_task: f.pay_basis === "task" && f.max_minutes_per_task ? Number(f.max_minutes_per_task) : null,
    }),
    onSuccess: (p) => { qc.invalidateQueries({ queryKey: ["projects"] }); router.push(`/ops/projects/${p.id}`); },
  });
  return (
    <>
      <PageHeader title="New project" subtitle="Requirements here drive ranked matching. Mandatory skills and minimum years are hard filters; the rest is scored." />
      <form className="space-y-6" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
        <Card className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Project name" htmlFor="pname"><Input id="pname" required minLength={3} value={f.name} onChange={(e) => set({ name: e.target.value })} /></Field>
            <Field label="Client" htmlFor="client"><Input id="client" value={f.client_name} onChange={(e) => set({ client_name: e.target.value })} /></Field>
          </div>
          <Field label="Description" htmlFor="desc"><Textarea id="desc" rows={4} value={f.description} onChange={(e) => set({ description: e.target.value })} /></Field>
        </Card>
        <Card className="space-y-4">
          <h2 className="font-semibold">Who we need</h2>
          <Field label="Mandatory skills" htmlFor="mand" hint="Experts without these are shown as ineligible"><TagInput id="mand" value={f.mandatory_skills} onChange={(v) => set({ mandatory_skills: v })} /></Field>
          <Field label="Preferred skills" htmlFor="pref"><TagInput id="pref" value={f.preferred_skills} onChange={(v) => set({ preferred_skills: v })} /></Field>
          <Field label="Domains" htmlFor="doms"><TagInput id="doms" value={f.domains} onChange={(v) => set({ domains: v })} /></Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Minimum years" htmlFor="miny"><Input id="miny" type="number" min={0} value={f.min_years_experience} onChange={(e) => set({ min_years_experience: e.target.value })} /></Field>
            <Field label="Capacity (experts)" htmlFor="cap"><Input id="cap" type="number" min={1} required value={f.capacity} onChange={(e) => set({ capacity: e.target.value })} /></Field>
            <Field label="Weekly hours" htmlFor="wh"><Input id="wh" type="number" min={1} max={80} value={f.weekly_hours} onChange={(e) => set({ weekly_hours: e.target.value })} /></Field>
          </div>
        </Card>
        <Card className="space-y-4">
          <h2 className="font-semibold">Terms and project tests</h2>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Pay basis" htmlFor="basis" hint="How pay is calculated by default. Each expert's terms can still differ.">
              <Select id="basis" value={f.pay_basis} onChange={(e) => set({ pay_basis: e.target.value as "hour" | "task" })}>
                <option value="hour">Hourly</option><option value="task">Per accepted task</option>
              </Select>
            </Field>
            {f.pay_basis === "task" && <>
              <Field label="Minimum minutes per task" htmlFor="tmin" hint="The fastest a task is expected to take">
                <Input id="tmin" type="number" min={1} max={480} required value={f.min_minutes_per_task} onChange={(e) => set({ min_minutes_per_task: e.target.value })} />
              </Field>
              <Field label="Maximum minutes per task" htmlFor="tmax" hint="The slowest; tasks requested in bulk are planned at this pace">
                <Input id="tmax" type="number" min={Number(f.min_minutes_per_task) || 1} max={480} required value={f.max_minutes_per_task} onChange={(e) => set({ max_minutes_per_task: e.target.value })} />
              </Field>
            </>}
          </div>
          <div className="grid gap-4 sm:grid-cols-4">
            <Field label={f.pay_basis === "task" ? "Default rate per task" : "Default rate per hour"} htmlFor="rate"><Input id="rate" type="number" min={0} step="0.01" value={f.default_rate} onChange={(e) => set({ default_rate: e.target.value })} /></Field>
            <Field label="Currency" htmlFor="cur"><Input id="cur" maxLength={3} value={f.currency} onChange={(e) => set({ currency: e.target.value.toUpperCase() })} /></Field>
            <Field label="Start" htmlFor="sd"><Input id="sd" type="date" value={f.start_date} onChange={(e) => set({ start_date: e.target.value })} /></Field>
            <Field label="End" htmlFor="ed"><Input id="ed" type="date" value={f.end_date} onChange={(e) => set({ end_date: e.target.value })} /></Field>
          </div>
          <Field label="Project-specific tests" hint="Invited experts must pass these before they can be assigned. Earlier passes of the same version carry over.">
            <AssessmentPicker value={f.assessment_version_ids} onChange={(v) => set({ assessment_version_ids: v })} />
          </Field>
          <Field label="Required interviews" hint="Separate from tests. Invited experts complete these (or reuse a pass of the same version) before assignment.">
            <InterviewPicker value={f.interview_version_ids} onChange={(v) => set({ interview_version_ids: v })} />
          </Field>
        </Card>
        {create.error && <ErrorBox error={create.error} />}
        <div className="flex justify-end gap-2"><Button type="button" variant="secondary" onClick={() => router.back()}>Cancel</Button><Button type="submit" loading={create.isPending}>Create project</Button></div>
      </form>
    </>
  );
}
