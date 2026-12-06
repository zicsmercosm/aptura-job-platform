"use client";
import { Banknote, Briefcase, CalendarRange, Megaphone, MessagesSquare, ClipboardCheck, FileSignature, FolderKanban, Gavel, LayoutDashboard, LifeBuoy, Library, NotebookPen, Scale, ShieldCheck, Users } from "lucide-react";
import { Shell } from "@/components/shell";

const nav = [
  { href: "/ops", label: "Dashboard", icon: LayoutDashboard, exact: true },
  { href: "/ops/jobs", label: "Jobs", icon: Briefcase },
  { href: "/ops/reviews", label: "Assessment reviews", icon: ClipboardCheck },
  { href: "/ops/integrity", label: "Integrity review", icon: Scale },
  { href: "/ops/interviews", label: "Interviews", icon: MessagesSquare },
  { href: "/ops/onboarding", label: "Onboarding", icon: ShieldCheck },
  { href: "/ops/talent", label: "Talent pool", icon: Users },
  { href: "/ops/sourcing", label: "Sourcing", icon: Megaphone },
  { href: "/ops/projects", label: "Projects", icon: FolderKanban },
  { href: "/ops/proposals", label: "Proposals", icon: NotebookPen },
  { href: "/ops/capacity", label: "Capacity", icon: CalendarRange },
  { href: "/ops/assessments", label: "Assessment library", icon: Library },
  { href: "/ops/contracts", label: "Contracts", icon: FileSignature },
  { href: "/ops/earnings", label: "Earnings", icon: Banknote },
  { href: "/ops/compliance", label: "Compliance", icon: Gavel },
  { href: "/ops/support", label: "Support", icon: LifeBuoy },
];

export default function OpsLayout({ children }: { children: React.ReactNode }) {
  return <Shell role="ops" nav={nav} brand="Operations" dense>{children}</Shell>;
}
