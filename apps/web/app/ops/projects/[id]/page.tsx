"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import { toast } from "sonner";
import { ReasonModal } from "@/components/reason-modal";
import { HubEditor } from "@/components/hub-editor";
import { InterviewStepBadges } from "@/components/interview-step-badges";
import { ProjectPolicyEditor } from "@/components/project-policy";
import { ProposalFormsPanel } from "@/components/proposal-builder";
import { StaffingPanel } from "@/components/staffing-panel";
import { Check, Minus, X as XIcon } from "lucide-react";
import { SwapPanel } from "@/components/motion";
import { Badge, Button, Callout, Card, Empty, ErrorBox, Field, Input, Modal, PageHeader, PageSkeleton, Select, Spinner, StatusBadge, TabBar, Textarea } from "@/components/ui";
import { ApiError, api, post, type Blocker } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { date } from "@/lib/format";
import type { Membership, Project } from "@/lib/types";

type Match = {
  expert_id: string; name: string; headline: string | null; eligible: boolean; eligibility: "eligible" | "unknown" | "ineligible";
  fit: number | null; coverage: number;
  features: Record<string, number | null>; reasons: { kind: "positive" | "negative" | "neutral"; text: string }[];
  readiness: string; readiness_blockers: string[]; low_evidence: boolean;
};
type Matches = {
  policy_version: string; weights: Record<string, number>; embedding_model: string | null; embedding_space: string;
  embedding_current: boolean; results: Match[];
};
const ELIGIBILITY: Record<Match["eligibility"], { tone: "success" | "warning" | "danger"; text: string }> = {
  eligible: { tone: "success", text: "Eligible" }, unknown: { tone: "warning", text: "Eligibility unknown" }, ineligible: { tone: "danger", text: "Ineligible" },
};

const FEATURE_LABEL: Record<string, string> = { skills: "Skills", domain: "Domain", assessments: "Assessments", experience: "Experience", past_performance: "Past work" };
const ACTIVE = ["invited", "requirements_pending", "ready", "assigned"];

function errorToast(e: unknown) {
  if (e instanceof ApiError && e.blockedBy.length) toast.error(e.message, { description: e.blockedBy.map((b) => `• ${b.message}`).join("\n") });
  else toast.error((e as Error).message);
}

export default function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const project = useQuery({ queryKey: ["project", id], queryFn: () => api<Project>(`/ops/projects/${id}`), refetchInterval: 4000 });
  const [tab, setTab] = useState<"team" | "matches" | "staffing" | "hub" | "policy" | "proposals">("team");
  const status = useMutation({
    mutationFn: (s: string) => post<Project>(`/ops/projects/${id}/status`, { status: s }),
    onSuccess: (p) => qc.setQueryData(["project", id], p),
    onError: errorToast,
  });
  if (project.isLoading) return <PageSkeleton label="Loading project" rows={2} />;
  if (project.error || !project.data) return <ErrorBox error={project.error} />;
  const p = project.data;
  const active = p.memberships.filter((m) => ACTIVE.includes(m.status));
  const past = p.memberships.filter((m) => !ACTIVE.includes(m.status));

  return (
    <>
      <PageHeader
        title={p.name}
        subtitle={<span className="flex flex-wrap items-center gap-2"><StatusBadge status={p.status} />{p.client_name ?? "Internal"} · {p.assigned_count}/{p.capacity} staffed{p.start_date && ` · ${date(p.start_date)} – ${date(p.end_date)}`}</span>}
        actions={p.status === "open" ? <Button variant="secondary" loading={status.isPending} onClick={() => status.mutate("closed")}>Close project</Button> : <Button loading={status.isPending} onClick={() => status.mutate("open")}>Reopen</Button>}
      />
      <Card className="mb-6 grid gap-4 text-sm md:grid-cols-3">
        <div><p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">Mandatory</p><div className="flex flex-wrap gap-1.5">{p.mandatory_skills.length ? p.mandatory_skills.map((s) => <Badge key={s} tone="info">{s}</Badge>) : "–"}{p.min_years_experience != null && <Badge>{p.min_years_experience}+ yrs</Badge>}</div></div>
        <div><p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">Preferred / domains</p><div className="flex flex-wrap gap-1.5">{p.preferred_skills.map((s) => <Badge key={s}>{s}</Badge>)}{p.domains.map((d) => <Badge key={d}>{d}</Badge>)}</div></div>
        <div><p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">Project tests</p>{p.assessments.length ? p.assessments.map((a) => <p key={a.version_id}>{a.name} v{a.version}</p>) : <p className="text-muted">None</p>}</div>
      </Card>

      <TabBar label="Project sections" value={tab} onChange={setTab} layoutId="project-tab"
        items={[{ value: "team", label: `Team (${active.length})` }, { value: "matches", label: "Ranked matches" }, { value: "staffing", label: "Staffing" },
          { value: "hub", label: "Project Hub" }, { value: "policy", label: "Compliance policy" }, { value: "proposals", label: "Proposal forms" }]} />
      <SwapPanel id={tab}>
        {tab === "team" ? <Team p={p} active={active} past={past} onFind={() => setTab("matches")} /> : tab === "matches" ? <MatchList p={p} />
          : tab === "staffing" ? <StaffingPanel projectId={p.id} /> : tab === "hub" ? <HubEditor projectId={p.id} />
          : tab === "policy" ? <ProjectPolicyEditor projectId={p.id} /> : <ProposalFormsPanel projectId={p.id} />}
      </SwapPanel>
    </>
  );
}

function Team({ p, active, past, onFind }: { p: Project; active: Membership[]; past: Membership[]; onFind: () => void }) {
  const qc = useQueryClient();
  const [ending, setEnding] = useState<{ m: Membership; action: "remove" | "complete" } | null>(null);
  const [rating, setRating] = useState("4");
  const refresh = () => { qc.invalidateQueries({ queryKey: ["project", p.id] }); qc.invalidateQueries({ queryKey: ["projects"] }); };
  const { data: me } = useMe();
  const isAdmin = !!me?.roles.includes("admin");
  const [overriding, setOverriding] = useState<{ m: Membership; blockers: Blocker[] } | null>(null);
  const assign = useMutation({
    mutationFn: (b: { mid: string; override?: { reason: string; messages: string[] } }) => post(`/ops/memberships/${b.mid}/assign`, b.override ? { override: b.override } : {}),
    onSuccess: (_, b) => { toast.success(b.override ? "Assigned with a recorded override" : "Assigned"); setOverriding(null); refresh(); },
    onError: (e, b) => {
      // Only eligibility blockers can be overridden, and only by an admin; everything else must be resolved first.
      const m = active.find((x) => x.id === b.mid);
      if (b.override && m && e instanceof ApiError && e.code === "override_mismatch" && e.blockedBy.length && e.blockedBy.every((x) => x.overridable)) {
        // The blockers changed while the dialog was open: show the current ones and wait for a new confirmation.
        // Same membership, so the dialog keeps its key and the reason already typed.
        setOverriding({ m, blockers: e.blockedBy });
        toast.error("The blockers changed. Review them and confirm again.");
      } else if (!b.override && isAdmin && m && e instanceof ApiError && e.blockedBy.length && e.blockedBy.every((x) => x.overridable)) setOverriding({ m, blockers: e.blockedBy });
      else errorToast(e);
    },
  });
  const end = useMutation({
    mutationFn: (b: { mid: string; action: string; reason: string; rating?: number }) => post(`/ops/memberships/${b.mid}/end`, { action: b.action, reason: b.reason || null, rating: b.rating ?? null }),
    onSuccess: (_, b) => { toast.success(b.action === "remove" ? "Removed from project. History kept." : "Marked complete"); setEnding(null); refresh(); },
    onError: errorToast,
  });
  return (
    <div className="space-y-6">
      {active.length === 0 ? <Empty title="No one invited yet" action={<Button onClick={onFind}>Find experts</Button>}>Use ranked matches to invite qualified experts.</Empty> : (
        <div className="space-y-3">
          {active.map((m) => (
            <Card key={m.id} className="flex flex-wrap items-start justify-between gap-4" data-testid="member-row">
              <div className="space-y-1.5">
                <div className="flex items-center gap-2"><Link className="font-semibold hover:text-primary" href={`/ops/experts/${m.expert_id}`}>{m.expert_name}</Link><StatusBadge status={m.status} /></div>
                {m.terms && <p className="text-sm text-muted">{m.terms.role} · {m.terms.currency} {m.terms.rate}/{m.terms.rate_unit}{m.terms.weekly_hours && ` · ${m.terms.weekly_hours} h/wk`} · terms v{m.terms.version}{m.terms.accepted_at ? " accepted" : ""}</p>}
                {m.steps.length > 0 && <div className="flex flex-wrap gap-1.5">{m.steps.map((s) => <Badge key={s.requirement_id} tone={s.status === "satisfied" ? "success" : s.status === "failed" ? "danger" : "warning"}>{s.name}{s.score != null && ` ${s.score}%`}{s.carried_over && " ↺"}</Badge>)}</div>}
                {(m.interview_steps ?? []).length > 0 && <div className="flex flex-wrap gap-1.5"><InterviewStepBadges steps={m.interview_steps}
                  canWithdraw={["invited", "requirements_pending", "ready"].includes(m.status)} onChanged={refresh} /></div>}
                {m.status !== "assigned" && m.blockers.length > 0 && <ul className="ml-4 list-disc space-y-0.5 text-xs text-warning">{m.blockers.map((b) => <li key={b.code}>{b.message}{b.overridable && " (admin can override with a reason)"}</li>)}</ul>}
                {m.credit && <p className="text-xs text-muted">Referral credit: {m.credit.channel === "inbound" && !m.credit.credited_to ? "none (found in the pool)" : `${m.credit.channel}${m.credit.credited_to ? ` · ${m.credit.credited_to}` : ""}`}</p>}
                {m.eligibility_override && <p className="text-xs text-muted" data-testid="override-note"><Badge tone="warning">Override</Badge> {m.eligibility_override.messages.join("; ")}. Reason: {m.eligibility_override.reason}</p>}
              </div>
              <div className="flex gap-2">
                {m.status !== "assigned" && <Button size="sm" loading={assign.isPending && assign.variables?.mid === m.id} onClick={() => assign.mutate({ mid: m.id })} data-testid="assign">Assign</Button>}
                {m.status === "assigned" && <Button size="sm" variant="secondary" onClick={() => setEnding({ m, action: "complete" })}>Complete</Button>}
                <Button size="sm" variant="danger" onClick={() => setEnding({ m, action: "remove" })} data-testid="remove">{m.status === "assigned" ? "Remove" : "Withdraw"}</Button>
              </div>
            </Card>
          ))}
        </div>
      )}
      {past.length > 0 && (
        <div>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">History</h3>
          <div className="overflow-hidden rounded-xl border border-border bg-surface text-sm">
            {past.map((m) => <div key={m.id} className="flex items-center justify-between border-t border-border px-4 py-2.5 first:border-t-0"><Link href={`/ops/experts/${m.expert_id}`} className="hover:text-primary">{m.expert_name}</Link><span className="flex items-center gap-2 text-muted">{m.end_reason && <span className="max-w-xs truncate">{m.end_reason}</span>}{date(m.ended_at)}<StatusBadge status={m.status} /></span></div>)}
          </div>
        </div>
      )}
      {overriding && <ReasonModal key={overriding.m.id} open title={`Assign ${overriding?.m.expert_name ?? ""} despite eligibility blockers`} confirm="Assign with override" tone="danger"
        label="Why should this expert be assigned anyway? (10+ characters)" loading={assign.isPending} onClose={() => setOverriding(null)}
        onConfirm={(reason) => assign.mutate({ mid: overriding.m.id, override: { reason, messages: overriding.blockers.map((b) => b.message) } })}>
        <ul className="ml-4 list-disc text-sm text-warning">{overriding.blockers.map((b) => <li key={b.code}>{b.message}</li>)}</ul>
        <p className="text-sm text-muted">The override, the blockers it covers and your reason are stored on the membership and in the expert&apos;s history (visible to ops, not to the expert).</p>
      </ReasonModal>}
      <ReasonModal open={!!ending} title={ending?.action === "complete" ? `Complete ${ending.m.expert_name}'s engagement` : `Remove ${ending?.m.expert_name ?? ""}`}
        confirm={ending?.action === "complete" ? "Mark complete" : "Remove"} tone={ending?.action === "complete" ? "primary" : "danger"} required={ending?.action === "remove"}
        label={ending?.action === "complete" ? "Note (optional)" : "Reason"} loading={end.isPending} onClose={() => setEnding(null)}
        onConfirm={(reason) => ending && end.mutate({ mid: ending.m.id, action: ending.action, reason, rating: ending.action === "complete" ? Number(rating) : undefined })}>
        {ending?.action === "complete" && <Field label="Performance rating" htmlFor="rating" hint="Feeds the past-performance signal in future matching"><Select id="rating" value={rating} onChange={(e) => setRating(e.target.value)}>{[5, 4, 3, 2, 1].map((r) => <option key={r} value={r}>{r} / 5</option>)}</Select></Field>}
        {ending?.action === "remove" && <p className="text-sm text-muted">They lose access to the project. Their record, scores and history stay.</p>}
      </ReasonModal>
    </div>
  );
}

function MatchList({ p }: { p: Project }) {
  const [minCoverage, setMinCoverage] = useState("0");
  const [showIneligible, setShowIneligible] = useState(false);
  const [inviting, setInviting] = useState<Match | null>(null);
  const { data, isLoading } = useQuery({ queryKey: ["matches", p.id, minCoverage], queryFn: () => api<Matches>(`/ops/projects/${p.id}/matches?min_coverage=${minCoverage}`) });
  const memberIds = new Set(p.memberships.filter((m) => ACTIVE.includes(m.status)).map((m) => m.expert_id));
  if (isLoading || !data) return <Spinner label="Ranking experts" />;
  const rows = data.results.filter((r) => showIneligible || r.eligibility !== "ineligible");
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-4 text-sm">
        <Field label="Minimum evidence coverage" htmlFor="cov"><Select id="cov" value={minCoverage} onChange={(e) => setMinCoverage(e.target.value)}><option value="0">Any</option><option value="0.5">50%+</option><option value="0.8">80%+</option></Select></Field>
        <label className="flex items-center gap-2 pb-2"><input type="checkbox" checked={showIneligible} onChange={(e) => setShowIneligible(e.target.checked)} /> Show ineligible</label>
        <p className="ml-auto pb-2 text-xs text-muted">Policy {data.policy_version} · weights {Object.entries(data.weights).map(([k, w]) => `${FEATURE_LABEL[k] ?? k} ${w}`).join(", ")}. Fit uses only known features; coverage shows how much was known.</p>
      </div>
      {!data.embedding_current && <div data-testid="embedding-stale"><Callout tone="neutral" className="text-xs">Semantic similarity is left out of the domain score until the project&apos;s embedding is recomputed for the current text and model ({data.embedding_space}).</Callout></div>}
      <p className="text-xs text-muted">Fit is a weighted match score on known evidence, not a probability of success. Mandatory requirements are checked separately and never averaged in.</p>
      {rows.length === 0 ? <Empty title="No eligible experts">Loosen the coverage filter or show ineligible experts to see who is close.</Empty> : rows.map((r, i) => (
        <Card key={r.expert_id} className={`space-y-4 ${r.eligibility === "ineligible" ? "opacity-75" : ""}`} data-testid="match-row">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex min-w-0 items-start gap-3">
              <span className="tnum mt-0.5 w-6 text-right text-sm text-muted">{i + 1}</span>
              <div className="min-w-0">
                <Link className="font-semibold hover:text-primary hover:underline" href={`/ops/experts/${r.expert_id}`}>{r.name}</Link>
                <p className="text-sm text-muted">{r.headline}</p>
              </div>
            </div>
            {memberIds.has(r.expert_id) ? <Badge>On team</Badge> : r.eligibility !== "ineligible" && p.status === "open" && <Button size="sm" onClick={() => setInviting(r)} data-testid="invite">Invite</Button>}
          </div>
          <dl className="ml-9 grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div className="rounded-lg bg-surface-2 px-3 py-2"><dt className="text-xs text-muted">Professional fit</dt><dd className="tnum mt-0.5 text-lg font-semibold leading-tight">{r.fit != null ? Math.round(r.fit) : "–"}<span className="text-xs font-normal text-muted"> /100</span></dd></div>
            <div className="rounded-lg bg-surface-2 px-3 py-2"><dt className="text-xs text-muted">Mandatory requirements</dt><dd className="mt-1"><Badge dot tone={ELIGIBILITY[r.eligibility].tone}>{ELIGIBILITY[r.eligibility].text}</Badge></dd></div>
            <div className="rounded-lg bg-surface-2 px-3 py-2" title={r.readiness_blockers.join("\n") || undefined}><dt className="text-xs text-muted">Qualification and onboarding</dt><dd className="mt-1"><StatusBadge status={r.readiness} /></dd></div>
            <div className="rounded-lg bg-surface-2 px-3 py-2"><dt className="text-xs text-muted">Evidence coverage</dt><dd className={`tnum mt-0.5 text-lg font-semibold leading-tight ${r.low_evidence ? "text-warning" : ""}`}>{Math.round(r.coverage * 100)}%</dd></div>
          </dl>
          {r.readiness_blockers.length > 0 && <p className="ml-9 text-xs text-muted">Readiness: {r.readiness_blockers.join(" · ")}</p>}
          <div className="ml-9 grid gap-x-6 gap-y-2 sm:grid-cols-5">
            {Object.keys(data.weights).map((k) => (
              <div key={k}>
                <div className="flex justify-between text-xs text-muted"><span>{FEATURE_LABEL[k] ?? k}</span><span className="tnum">{r.features[k] == null ? "unknown" : Math.round(r.features[k] as number)}</span></div>
                <div className={`mt-1 h-1.5 rounded-full ${r.features[k] == null ? "bg-[repeating-linear-gradient(135deg,var(--border-strong)_0_3px,transparent_3px_6px)]" : "bg-surface-3"}`}>{r.features[k] != null && <div className="h-1.5 rounded-full bg-primary" style={{ width: `${Math.round(r.features[k] as number)}%` }} />}</div>
              </div>
            ))}
          </div>
          <div className="ml-9">
            <p className="mb-1 text-xs font-medium text-muted">Why this ranking</p>
            <ul className="space-y-1 text-sm">
              {r.reasons.map((x, j) => <li key={j} className="flex items-start gap-1.5">{x.kind === "positive" ? <Check className="mt-0.5 size-4 shrink-0 text-success" aria-label="Positive" /> : x.kind === "negative" ? <XIcon className="mt-0.5 size-4 shrink-0 text-danger" aria-label="Negative" /> : <Minus className="mt-0.5 size-4 shrink-0 text-subtle" aria-label="Neutral" />}<span className={x.kind === "neutral" ? "text-muted" : ""}>{x.text}</span></li>)}
              {r.low_evidence && <li className="flex items-start gap-1.5 text-warning"><Minus className="mt-0.5 size-4 shrink-0" aria-hidden />Low evidence: treat this score with care</li>}
            </ul>
          </div>
        </Card>
      ))}
      {inviting && <InviteModal p={p} m={inviting} onClose={() => setInviting(null)} />}
    </div>
  );
}

function InviteModal({ p, m, onClose }: { p: Project; m: Match; onClose: () => void }) {
  const qc = useQueryClient();
  const [rate, setRate] = useState(p.default_rate ?? "");
  const [hours, setHours] = useState(p.weekly_hours ? String(p.weekly_hours) : "");
  const [role, setRole] = useState("expert");
  const [notes, setNotes] = useState("");
  const [unit, setUnit] = useState<"hour" | "task" | "fixed">("hour");
  const invite = useMutation({
    mutationFn: () => post(`/ops/projects/${p.id}/invitations`, { expert_id: m.expert_id, rate: Number(rate), currency: p.currency, weekly_hours: hours ? Number(hours) : null, role, notes, rate_unit: unit }),
    onSuccess: () => { toast.success(`Invited ${m.name}`); qc.invalidateQueries({ queryKey: ["project", p.id] }); onClose(); },
    onError: errorToast,
  });
  return (
    <Modal open onClose={onClose} title={`Invite ${m.name}`}>
      <div className="space-y-4">
        <div className="grid grid-cols-2 gap-4">
          <Field label={`Rate (${p.currency} ${unit === "hour" ? "per hour" : unit === "task" ? "per accepted task" : "fixed per week"})`} htmlFor="irate"><Input id="irate" type="number" min={0} step="0.01" required value={rate} onChange={(e) => setRate(e.target.value)} /></Field>
          <Field label="Weekly hours" htmlFor="ihours"><Input id="ihours" type="number" min={1} max={80} value={hours} onChange={(e) => setHours(e.target.value)} /></Field>
        </div>
        <Field label="Pay calculation" htmlFor="iunit" hint="How pay is calculated. How often it is paid is the project's payment policy.">
          <Select id="iunit" value={unit} onChange={(e) => setUnit(e.target.value as typeof unit)}>
            <option value="hour">Hourly</option><option value="task">Per accepted task</option><option value="fixed">Fixed amount per week</option>
          </Select>
        </Field>
        <Field label="Role" htmlFor="irole"><Input id="irole" value={role} onChange={(e) => setRole(e.target.value)} /></Field>
        <Field label="Notes for the expert" htmlFor="inotes"><Textarea id="inotes" rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
        <p className="text-xs text-muted">The ranking snapshot (fit {m.fit != null ? Math.round(m.fit) : "–"}, coverage {Math.round(m.coverage * 100)}%) is saved with the invitation.</p>
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={invite.isPending} disabled={rate === ""} onClick={() => invite.mutate()} data-testid="confirm-invite">Send invitation</Button></div>
      </div>
    </Modal>
  );
}
