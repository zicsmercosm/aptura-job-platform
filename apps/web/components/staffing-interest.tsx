"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { hrs } from "@/components/availability";
import { Badge, Button, Callout, ErrorBox, Spinner, StatusBadge } from "@/components/ui";
import { api, post } from "@/lib/api";

export type Potential = {
  committed_minutes: number; reserved_minutes: number; confirmed: boolean; declared_minutes: number | null;
  confirmed_spare_minutes: number | null; indicative_spare_minutes: number | null; indicative_basis: string | null;
  illustrative_target_minutes: number | null;
};
type Cand = { expert_id: string; name: string; headline: string | null; cohort: string; membership_id: string | null;
  matched_skills: string[]; capacity: Potential; spare_tasks?: { min: number; max: number } | null; requirements: { code: string; message: string }[]; interest_status: string | null };
type Candidates = { week_start: string; labels: Record<string, string>; groups: Record<string, Cand[]>; more?: Record<string, number>; accepting_responses: boolean; notice: string };
type Resp = { id: string; expert_id: string; name: string; cohort: string; status: string; interested_minutes: number | null;
  confirmed_total_minutes: number | null; capacity: Potential; rate: string | null; currency: string | null; rate_unit: string | null;
  rate_basis: string; potential_earnings: { amount: string | null; amount_max?: string | null; currency: string | null; method: string; note: string;
    expected_tasks?: { min: number; max: number } | null };
  next_step: string | null; membership_id: string | null; responded_at: string | null };

export function spareText(c: Potential) {
  if (c.confirmed) return `${hrs(c.confirmed_spare_minutes ?? 0)} spare (confirmed)`;
  if (c.indicative_spare_minutes != null) return `about ${hrs(c.indicative_spare_minutes)} spare (indicative, not confirmed)`;
  return "availability unknown";
}

const NEXT: Record<string, string> = {
  invite_to_project: "Invite to the project first",
  await_availability_confirmation: "Waiting for them to confirm availability",
  make_offer: "Ready for an offer",
};

/** Ask relevant experts whether they want extra work this week, and see their answers. Interest is never an offer. */
export function InterestPanel({ requestId, projectId, onOffer, open }: { requestId: string; projectId: string; open: boolean;
  onOffer: (expertId: string, hours: number) => void }) {
  const qc = useQueryClient();
  const [finding, setFinding] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const responses = useQuery({ queryKey: ["staffing-interest", requestId], queryFn: () => api<Resp[]>(`/ops/staffing-requests/${requestId}/interest`), refetchInterval: 10000 });
  const cands = useQuery({ queryKey: ["staffing-candidates", requestId], queryFn: () => api<Candidates>(`/ops/staffing-requests/${requestId}/interest-candidates`), enabled: finding });
  const ask = useMutation({
    mutationFn: () => post(`/ops/staffing-requests/${requestId}/interest`, { expert_ids: picked }),
    onSuccess: () => {
      setPicked([]);
      qc.invalidateQueries({ queryKey: ["staffing-interest", requestId] });
      qc.invalidateQueries({ queryKey: ["staffing-candidates", requestId] });
      qc.invalidateQueries({ queryKey: ["staffing", projectId] });
      toast.success("Asked. Each expert gets one card and one notification for the week.");
    },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <div className="space-y-3" data-testid="interest-panel">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-xs font-semibold uppercase tracking-wide text-muted">Interest</p>
        {open && !finding && <Button size="sm" variant="secondary" onClick={() => setFinding(true)} data-testid="find-interest">Find people to ask</Button>}
      </div>
      {responses.data && responses.data.length > 0 && (
        <ul className="divide-y divide-border rounded-lg border border-border text-sm">
          {responses.data.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2 px-3 py-2" data-testid="interest-response">
              <Link className="font-medium hover:underline" href={`/ops/experts/${r.expert_id}`}>{r.name}</Link>
              <StatusBadge status={r.status} />
              {r.interested_minutes != null && <span className="tnum">{hrs(r.interested_minutes)}</span>}
              {r.potential_earnings.amount && <span className="tnum text-xs text-muted">≈ {r.potential_earnings.currency} {r.potential_earnings.amount}{r.potential_earnings.amount_max && r.potential_earnings.amount_max !== r.potential_earnings.amount ? `–${r.potential_earnings.amount_max}` : ""}{r.potential_earnings.expected_tasks ? ` for ${r.potential_earnings.expected_tasks.min}–${r.potential_earnings.expected_tasks.max} tasks` : ""}{r.rate_basis !== "engagement_terms" ? " (indicative)" : ""}</span>}
              <span className="text-xs text-muted">{spareText(r.capacity)}</span>
              {r.next_step && <Badge tone={r.next_step === "make_offer" ? "success" : "warning"}>{NEXT[r.next_step]}</Badge>}
              {open && r.next_step === "make_offer" && r.interested_minutes && (
                <Button size="sm" className="ml-auto" onClick={() => onOffer(r.expert_id, r.interested_minutes! / 60)}>Offer {hrs(r.interested_minutes)}</Button>
              )}
              {r.next_step === "invite_to_project" && <Link className="ml-auto text-xs text-primary hover:underline" href={`/ops/projects/${projectId}?tab=matches`}>Invite via Ranked matches</Link>}
            </li>
          ))}
        </ul>
      )}
      {finding && (cands.isLoading ? <Spinner label="Finding relevant experts" /> : cands.error ? <ErrorBox error={cands.error} /> : cands.data && (
        <div className="space-y-3">
          <Callout tone="neutral" className="text-xs">{cands.data.notice} Experts outside the project see the opportunity title only, never the project or client.</Callout>
          {Object.entries(cands.data.groups).map(([cohort, rows]) => (
            <fieldset key={cohort} className="rounded-lg border border-border p-3">
              <legend className="px-1 text-sm font-medium">{cands.data!.labels[cohort]} <span className="text-muted">({rows.length}{cands.data!.more?.[cohort] ? ` shown, ${cands.data!.more[cohort]} more after you ask these` : ""})</span></legend>
              {rows.length === 0 ? <p className="text-xs text-muted">Nobody right now.</p> : (
                <ul className="space-y-1.5 text-sm">
                  {rows.map((c) => {
                    const asked = !!c.interest_status;
                    return (
                      <li key={c.expert_id} className="flex flex-wrap items-center gap-2">
                        <input id={`ask-${requestId}-${c.expert_id}`} type="checkbox" disabled={asked || !cands.data!.accepting_responses}
                          checked={picked.includes(c.expert_id)} onChange={(e) => setPicked(e.target.checked ? [...picked, c.expert_id] : picked.filter((x) => x !== c.expert_id))} />
                        <label htmlFor={`ask-${requestId}-${c.expert_id}`} className="font-medium">{c.name}</label>
                        {c.matched_skills.map((s) => <Badge key={s} tone="info">{s}</Badge>)}
                        <span className="text-xs text-muted">{spareText(c.capacity)}{c.spare_tasks ? ` · ≈ ${c.spare_tasks.min}–${c.spare_tasks.max} tasks` : ""}</span>
                        {asked && <StatusBadge status={c.interest_status!} />}
                        {c.requirements.length > 0 && <span className="w-full pl-6 text-xs text-muted">Before an offer: {c.requirements.map((r) => r.message).join(" · ")}</span>}
                      </li>
                    );
                  })}
                </ul>
              )}
            </fieldset>
          ))}
          <ErrorBox error={ask.error} />
          <div className="flex gap-2">
            <Button size="sm" disabled={!picked.length} loading={ask.isPending} onClick={() => ask.mutate()} data-testid="ask-interest">Ask {picked.length || ""} for interest</Button>
            <Button size="sm" variant="ghost" onClick={() => { setFinding(false); setPicked([]); }}>Done</Button>
          </div>
        </div>
      ))}
    </div>
  );
}
