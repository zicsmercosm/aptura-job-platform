import { ChevronRight, ClipboardCheck, Clock, MapPin } from "lucide-react";
import Link from "next/link";
import { Badge, StatusBadge } from "@/components/ui";
import { money } from "@/lib/format";
import type { Job } from "@/lib/types";

export function JobCard({ job, href }: { job: Job; href: string }) {
  const extra = job.skills.length - 4;
  return (
    <Link href={href} className="group block rounded-xl border border-border bg-surface p-5 shadow-xs transition-[border-color,box-shadow] hover:border-border-strong hover:shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div className="min-w-0 flex-1">
          <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
            <Badge tone={job.job_type === "evergreen" ? "info" : "success"}>{job.job_type === "evergreen" ? "Talent pool" : "Project role"}</Badge>
            {job.my_application && <StatusBadge status={job.my_application.status} />}
          </div>
          <h3 className="font-semibold text-foreground group-hover:text-primary">{job.title}</h3>
          <p className="mt-1 line-clamp-2 text-sm leading-relaxed text-muted">{job.summary}</p>
        </div>
        <div className="text-left sm:text-right">
          <p className="tnum font-semibold">{money(job.pay_min, job.pay_max, job.currency, job.pay_unit)}</p>
          {job.job_type === "evergreen" && <p className="text-xs text-muted">Indicative rate</p>}
        </div>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted">
        <span className="inline-flex items-center gap-1"><MapPin className="size-3.5" aria-hidden />{job.location}</span>
        {job.weekly_hours && <span className="inline-flex items-center gap-1"><Clock className="size-3.5" aria-hidden />{job.weekly_hours}{/^[\d\s.–-]+$/.test(job.weekly_hours) ? " h/week" : ""}</span>}
        <span className="inline-flex items-center gap-1"><ClipboardCheck className="size-3.5" aria-hidden />{job.steps.length} assessment step{job.steps.length === 1 ? "" : "s"}</span>
        <span className="flex flex-wrap gap-1">{job.skills.slice(0, 4).map((s) => <Badge key={s}>{s}</Badge>)}{extra > 0 && <Badge>+{extra}</Badge>}</span>
        <ChevronRight className="ml-auto size-4 text-subtle transition-transform group-hover:translate-x-0.5" aria-hidden />
      </div>
    </Link>
  );
}
