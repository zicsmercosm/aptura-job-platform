import { ClipboardCheck, Clock, MapPin } from "lucide-react";
import Link from "next/link";
import { Badge, StatusBadge } from "@/components/ui";
import { money } from "@/lib/format";
import type { Job } from "@/lib/types";

export function JobCard({ job, href }: { job: Job; href: string }) {
  return (
    <Link href={href} className="block rounded-xl border border-border bg-surface p-5 transition hover:border-primary/50 hover:shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold">{job.title}</h3>
          <p className="mt-1 text-sm text-muted">{job.summary}</p>
        </div>
        <div className="text-right">
          <p className="font-semibold">{money(job.pay_min, job.pay_max, job.currency, job.pay_unit)}</p>
          {job.job_type === "evergreen" && <p className="text-xs text-muted">Indicative rate</p>}
        </div>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-2 text-xs text-muted">
        <Badge tone={job.job_type === "evergreen" ? "info" : "success"}>{job.job_type === "evergreen" ? "Talent pool" : "Project role"}</Badge>
        <span className="inline-flex items-center gap-1"><MapPin className="size-3.5" />{job.location}</span>
        {job.weekly_hours && <span className="inline-flex items-center gap-1"><Clock className="size-3.5" />{job.weekly_hours}</span>}
        <span className="inline-flex items-center gap-1"><ClipboardCheck className="size-3.5" />{job.steps.length} assessment step{job.steps.length === 1 ? "" : "s"}</span>
        {job.skills.slice(0, 4).map((s) => <Badge key={s}>{s}</Badge>)}
        {job.my_application && <StatusBadge status={job.my_application.status} />}
      </div>
    </Link>
  );
}
