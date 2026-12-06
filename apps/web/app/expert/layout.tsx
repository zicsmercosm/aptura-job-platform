"use client";
import { Banknote, Briefcase, ClipboardList, MessagesSquare, FileText, FolderKanban, Home, LifeBuoy, NotebookPen, Scale, ShieldCheck, UserRound } from "lucide-react";
import { AssistantLauncher } from "@/components/assistant";
import { Shell } from "@/components/shell";

const nav = [
  { href: "/expert", label: "Home", icon: Home, exact: true },
  { href: "/expert/jobs", label: "Find work", icon: Briefcase },
  { href: "/expert/applications", label: "Applications", icon: FileText },
  { href: "/expert/onboarding", label: "Onboarding", icon: ShieldCheck },
  { href: "/expert/interviews", label: "Interviews", icon: MessagesSquare },
  { href: "/expert/projects", label: "Projects", icon: FolderKanban },
  { href: "/expert/proposals", label: "Proposals", icon: NotebookPen },
  { href: "/expert/earnings", label: "Earnings", icon: Banknote },
  { href: "/expert/profile", label: "Profile", icon: UserRound },
  { href: "/expert/pilot-reviews", label: "Pilot reviews", icon: ClipboardList },
  { href: "/expert/integrity", label: "Reviews of my work", icon: Scale },
  { href: "/expert/support", label: "Support", icon: LifeBuoy },
];

export default function ExpertLayout({ children }: { children: React.ReactNode }) {
  return <Shell role="expert" nav={nav} brand="Expert portal">{children}<AssistantLauncher /></Shell>;
}
