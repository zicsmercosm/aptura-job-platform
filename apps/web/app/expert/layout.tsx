"use client";
import { Banknote, Briefcase, ClipboardList, FileText, FolderKanban, Home, LifeBuoy, MessagesSquare, NotebookPen, Scale, ShieldCheck, UserRound } from "lucide-react";
import { AssistantLauncher } from "@/components/assistant";
import { Shell, type NavGroup } from "@/components/shell";

// Route paths are unchanged; only the grouping is presentational.
const nav: NavGroup[] = [
  { label: "Workspace", items: [{ href: "/expert", label: "Home", icon: Home, exact: true }] },
  { label: "Opportunities", items: [
    { href: "/expert/jobs", label: "Find work", icon: Briefcase },
    { href: "/expert/applications", label: "Applications", icon: FileText },
    { href: "/expert/interviews", label: "Interviews", icon: MessagesSquare },
    { href: "/expert/proposals", label: "Proposals", icon: NotebookPen },
  ] },
  { label: "My work", items: [
    { href: "/expert/projects", label: "Projects", icon: FolderKanban },
    { href: "/expert/earnings", label: "Earnings", icon: Banknote },
    { href: "/expert/pilot-reviews", label: "Pilot reviews", icon: ClipboardList },
    { href: "/expert/integrity", label: "Reviews of my work", icon: Scale },
  ] },
  { label: "Account", items: [
    { href: "/expert/profile", label: "Profile", icon: UserRound },
    { href: "/expert/onboarding", label: "Onboarding", icon: ShieldCheck },
    { href: "/expert/support", label: "Support", icon: LifeBuoy },
  ] },
];

export default function ExpertLayout({ children }: { children: React.ReactNode }) {
  return <Shell role="expert" nav={nav} brand="Expert portal"><div className="pb-20 sm:pb-16">{children}</div><AssistantLauncher /></Shell>;
}
