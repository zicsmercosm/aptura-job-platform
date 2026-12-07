"use client";
import { Banknote, BookOpenCheck, Briefcase, CalendarRange, ClipboardCheck, FileSignature, FolderKanban, Gavel, LayoutDashboard, LifeBuoy, Library, Megaphone, MessagesSquare, NotebookPen, Scale, Settings, ShieldCheck, Users } from "lucide-react";
import { Shell, type NavGroup } from "@/components/shell";

// Route paths and permissions are unchanged; only the grouping is presentational.
const nav: NavGroup[] = [
  { label: "Workspace", items: [{ href: "/ops", label: "Dashboard", icon: LayoutDashboard, exact: true }] },
  { label: "Recruitment", items: [
    { href: "/ops/jobs", label: "Jobs", icon: Briefcase },
    { href: "/ops/talent", label: "Talent pool", icon: Users },
    { href: "/ops/sourcing", label: "Sourcing", icon: Megaphone },
  ] },
  { label: "Qualification", items: [
    { href: "/ops/assessments", label: "Assessment library", icon: Library },
    { href: "/ops/reviews", label: "Assessment reviews", icon: ClipboardCheck },
    { href: "/ops/interview-library", label: "Interview library", icon: BookOpenCheck },
    { href: "/ops/interviews", label: "Interviews", icon: MessagesSquare },
    { href: "/ops/proposals", label: "Proposals", icon: NotebookPen },
  ] },
  { label: "Workforce", items: [
    { href: "/ops/projects", label: "Projects", icon: FolderKanban },
    { href: "/ops/capacity", label: "Capacity", icon: CalendarRange },
    { href: "/ops/onboarding", label: "Onboarding", icon: ShieldCheck },
  ] },
  { label: "Administration", items: [
    { href: "/ops/contracts", label: "Contracts", icon: FileSignature },
    { href: "/ops/earnings", label: "Earnings", icon: Banknote },
    { href: "/ops/compliance", label: "Compliance", icon: Gavel },
    { href: "/ops/integrity", label: "Integrity review", icon: Scale },
    { href: "/ops/support", label: "Support", icon: LifeBuoy },
    { href: "/ops/settings", label: "Settings", icon: Settings },
  ] },
];

export default function OpsLayout({ children }: { children: React.ReactNode }) {
  return <Shell role="ops" nav={nav} brand="Operations" dense>{children}</Shell>;
}
