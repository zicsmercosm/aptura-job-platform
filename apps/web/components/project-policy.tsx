"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, ErrorBox, Input, Spinner, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";

// Same limit as the API (policy.MAX_PROJECT_DECLARATIONS): approved templates can compose up to 20 declarations.
const MAX_PROJECT_DECLARATIONS = 20;

type Decl = { id: string; text: string };
type PolicyVersion = { id: string; version: number; rules: Record<string, boolean>; declarations: Decl[]; notes: string; created_at: string };
type PolicyView = { current: PolicyVersion | null; history: PolicyVersion[]; effective_rules: Record<string, boolean>; declarations: { key: string; text: string; policy_id: string; policy_version: string }[] };

/** Versioned project compliance policy. It can only add to the platform-mandatory safeguards. */
export function ProjectPolicyEditor({ projectId }: { projectId: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["project-policy", projectId], queryFn: () => api<PolicyView>(`/ops/projects/${projectId}/policy`) });
  const [noAiBriefs, setNoAiBriefs] = useState(false);
  const [decls, setDecls] = useState<Decl[]>([]);
  const [notes, setNotes] = useState("");
  useEffect(() => {
    const c = q.data?.current;
    setNoAiBriefs(!!c?.rules.ai_written_briefs_prohibited);
    setDecls(c?.declarations ?? []);
  }, [q.data?.current?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = useMutation({
    mutationFn: () => post(`/ops/projects/${projectId}/policy`, { rules: noAiBriefs ? { ai_written_briefs_prohibited: true } : {}, declarations: decls, notes }),
    onSuccess: () => { toast.success("New policy version saved"); setNotes(""); qc.invalidateQueries({ queryKey: ["project-policy", projectId] }); },
  });
  if (q.isLoading) return <Spinner />;
  // Saving replaces the policy with a new version, so never offer it without knowing the current one.
  if (q.isError || !q.data) return <Card className="space-y-3"><ErrorBox error={q.error} /><Button variant="secondary" onClick={() => q.refetch()}>Try again</Button></Card>;
  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
      <Card className="space-y-4">
        <div>
          <h2 className="font-semibold">Project policy {q.data?.current ? <Badge>v{q.data.current.version}</Badge> : <Badge>platform defaults only</Badge>}</h2>
          <p className="text-sm text-muted">Platform-mandatory safeguards (independent work, confidentiality, sensitive-data checks, human decisions) always apply and can&apos;t be switched off here. Saving creates a new version; experts on the project confirm new declarations before more staffing.</p>
        </div>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={noAiBriefs} onChange={(e) => setNoAiBriefs(e.target.checked)} /> Prohibit AI-written briefs and proposals (adds a declaration and restricts the assistant while drafting)</label>
        <div className="space-y-2">
          <p className="text-sm font-medium">Project declarations</p>
          {decls.map((d, i) => (
            <div key={i} className="flex gap-2">
              <Input aria-label="Declaration id" className="w-40" value={d.id} onChange={(e) => setDecls(decls.map((x, j) => (j === i ? { ...x, id: e.target.value } : x)))} />
              <Input aria-label="Declaration text" value={d.text} onChange={(e) => setDecls(decls.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))} />
              <Button variant="ghost" size="sm" onClick={() => setDecls(decls.filter((_, j) => j !== i))}>Remove</Button>
            </div>
          ))}
          {decls.length < MAX_PROJECT_DECLARATIONS && <Button variant="secondary" size="sm" onClick={() => setDecls([...decls, { id: `declaration_${decls.length + 1}`, text: "" }])}>Add declaration</Button>}
        </div>
        <Textarea rows={2} aria-label="Change notes" placeholder="What changed and why (kept with this version)" value={notes} onChange={(e) => setNotes(e.target.value)} />
        <ErrorBox error={save.error} />
        <Button loading={save.isPending} onClick={() => save.mutate()}>Save as new version</Button>
      </Card>
      <Card className="space-y-3 self-start text-sm">
        <h3 className="font-semibold">In force now</h3>
        <ul className="space-y-1">{(q.data?.declarations ?? []).map((d) => <li key={d.key}>{d.text}<span className="block text-xs text-muted">{d.policy_id} v{d.policy_version}</span></li>)}</ul>
        <h3 className="font-semibold">History</h3>
        {(q.data?.history ?? []).length === 0 ? <p className="text-muted">No project policy yet.</p> : q.data!.history.map((h) => (
          <p key={h.id}>v{h.version} · {dateTime(h.created_at)}{h.notes && ` · ${h.notes}`}</p>
        ))}
      </Card>
    </div>
  );
}
