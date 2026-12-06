"use client";
import Link from "next/link";
import { Empty, LinkButton, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { date } from "@/lib/format";
import { useApplications } from "@/lib/expert-queries";

export default function MyApplications() {
  const { data, isLoading } = useApplications();
  if (isLoading) return <Spinner />;
  return (
    <>
      <PageHeader title="Applications" />
      {!data?.length ? <Empty title="No applications yet" action={<LinkButton href="/expert/jobs">Find work</LinkButton>} /> : (
        <div className="overflow-hidden rounded-xl border border-border bg-surface">
          <table className="w-full text-sm">
            <thead className="bg-surface-2 text-left text-xs uppercase text-muted"><tr><th className="px-4 py-2">Job</th><th className="px-4 py-2">Applied</th><th className="px-4 py-2">Steps</th><th className="px-4 py-2">Status</th></tr></thead>
            <tbody>
              {data.map((a) => (
                <tr key={a.id} className="border-t border-border">
                  <td className="px-4 py-3"><Link className="font-medium hover:text-primary" href={`/expert/applications/${a.id}`}>{a.job_title}</Link></td>
                  <td className="px-4 py-3 text-muted">{date(a.submitted_at)}</td>
                  <td className="px-4 py-3 text-muted">{a.steps.filter((s) => s.status === "satisfied").length}/{a.steps.length} passed</td>
                  <td className="px-4 py-3"><StatusBadge status={a.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
