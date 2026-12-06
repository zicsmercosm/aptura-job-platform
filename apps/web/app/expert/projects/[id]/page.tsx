"use client";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink, FileText, Megaphone, PlayCircle } from "lucide-react";
import { use } from "react";
import { Badge, Card, Empty, ErrorBox, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";

type Res = { id: string; kind: string; title: string; body: string; url: string | null; pinned: boolean; file: { filename: string; size_bytes: number } | null; updated_at: string | null };
type Hub = { project_id: string; project_name: string; membership_status: string; resources: Res[] };

const ORDER = ["announcement", "introduction", "instructions", "external_workspace", "document", "video", "working_policy", "payment_policy", "faq"];
const LABEL: Record<string, string> = {
  announcement: "Announcements", introduction: "Introduction", instructions: "Instructions", external_workspace: "Workspace",
  document: "Documents", video: "Videos", working_policy: "Working policy", payment_policy: "Payment policy", faq: "FAQs",
};

export default function ProjectHub({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const q = useQuery({ queryKey: ["hub", id], queryFn: () => api<Hub>(`/me/projects/${id}/hub`) });
  if (q.isLoading) return <Spinner />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const h = q.data;
  const groups = ORDER.map((k) => [k, h.resources.filter((r) => r.kind === k)] as const).filter(([, rs]) => rs.length);
  return (
    <>
      <PageHeader title={h.project_name} subtitle={<span className="flex items-center gap-2">Project Hub <StatusBadge status={h.membership_status} /></span>} />
      {h.membership_status !== "assigned" && <p className="mb-4 text-sm text-muted">You&apos;ll see the full hub once you&apos;re assigned to the team.</p>}
      {!groups.length ? <Empty title="Nothing here yet">Ops will add instructions and documents.</Empty> : (
        <div className="space-y-6">
          {groups.map(([kind, rs]) => (
            <section key={kind}>
              <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-muted">{LABEL[kind]}</h2>
              <div className="space-y-3">
                {rs.map((r) => (
                  <Card key={r.id} className={kind === "announcement" ? "border-l-4 border-l-primary" : ""} data-testid="hub-resource">
                    <p className="flex items-center gap-2 font-medium">
                      {kind === "announcement" ? <Megaphone className="size-4" /> : kind === "video" ? <PlayCircle className="size-4" /> : kind === "document" ? <FileText className="size-4" /> : null}
                      {r.title} {r.pinned && <Badge tone="info">Pinned</Badge>}
                    </p>
                    {r.body && (kind === "faq" ? <details className="mt-1 text-sm"><summary className="cursor-pointer text-muted">Answer</summary><p className="mt-1 whitespace-pre-line">{r.body}</p></details>
                      : <p className="mt-1 whitespace-pre-line text-sm">{r.body}</p>)}
                    {r.url && <a className="mt-2 inline-flex items-center gap-1 text-sm text-primary hover:underline" href={r.url} target="_blank" rel="noopener noreferrer">{kind === "external_workspace" ? "Open workspace" : "Open link"} <ExternalLink className="size-3.5" /></a>}
                    {r.file && <a className="mt-2 block text-sm text-primary hover:underline" href={`/api/v1/hub-resources/${r.id}/download`}>{r.file.filename} ({Math.ceil(r.file.size_bytes / 1024)} KB)</a>}
                  </Card>
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
    </>
  );
}
