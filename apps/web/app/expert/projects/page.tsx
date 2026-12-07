"use client";
import { ProjectCard } from "@/components/project-card";
import { Empty, PageHeader, Spinner } from "@/components/ui";
import { useMyProjects } from "@/lib/expert-queries";

export default function MyProjects() {
  const { data, isLoading } = useMyProjects();
  if (isLoading) return <Spinner />;
  const groups = [
    { title: "Invitations", items: (data ?? []).filter((m) => ["invited", "requirements_pending", "ready"].includes(m.status)) },
    { title: "Current projects", items: (data ?? []).filter((m) => m.status === "assigned") },
    { title: "Past", items: (data ?? []).filter((m) => ["completed", "removed", "declined"].includes(m.status)) },
  ];
  return (
    <>
      <PageHeader title="Projects" />
      {!data?.length ? <Empty title="No projects yet">When our team invites you to a project, it shows up here.</Empty> : (
        <div className="space-y-8">
          {groups.filter((g) => g.items.length).map((g) => (
            <section key={g.title}><h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-muted">{g.title}</h2><div className="space-y-3">{g.items.map((m) => <ProjectCard key={m.id} m={m} />)}</div></section>
          ))}
        </div>
      )}
    </>
  );
}
