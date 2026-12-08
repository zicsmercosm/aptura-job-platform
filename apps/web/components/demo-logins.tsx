"use client";
import { Badge, Card } from "@/components/ui";

// Synthetic demo accounts from the seed (all use the demo password). Picking one fills the sign-in form; the person
// still presses Sign in. The backend decides what each account can see.
export const DEMO_PASSWORD = "demo1234";
export const DEMO_ACCOUNTS: { email: string; name: string; role: string; group: "Operations" | "Experts" }[] = [
  { email: "ops@aptura.dev", name: "Olivia Patel", role: "Admin: every project", group: "Operations" },
  { email: "ops.atlas@aptura.dev", name: "Amara Okafor", role: "Atlas only", group: "Operations" },
  { email: "ops.meridian@aptura.dev", name: "Ben Hughes", role: "Meridian only", group: "Operations" },
  { email: "ops.multi@aptura.dev", name: "Carla Diaz", role: "Atlas and Meridian", group: "Operations" },
  { email: "ops.unassigned@aptura.dev", name: "Dev Malik", role: "No projects yet", group: "Operations" },
  { email: "compliance@aptura.dev", name: "Elena Rossi", role: "Compliance reviewer", group: "Operations" },
  { email: "finance@aptura.dev", name: "Marcus Reid", role: "Finance and payouts", group: "Operations" },
  { email: "maya.chen@example.com", name: "Maya Chen", role: "Additional work offers", group: "Experts" },
  { email: "daniel.okafor@example.com", name: "Daniel Okafor", role: "Working on Atlas", group: "Experts" },
  { email: "grace.mwangi@example.com", name: "Grace Mwangi", role: "Proposals", group: "Experts" },
  { email: "priya.raman@example.com", name: "Dr Priya Raman", role: "Clinical expert", group: "Experts" },
];

export function DemoLogins({ selected, onPick }: { selected: string; onPick: (email: string, password: string) => void }) {
  return (
    <Card className="mt-4 bg-surface-2/60 text-sm shadow-none" data-testid="demo-logins">
      <p className="font-medium">Demo accounts</p>
      <p className="mt-1 text-xs text-muted">Pick one to fill in the email and password, then press Sign in. All use the password <code>{DEMO_PASSWORD}</code>.</p>
      {(["Operations", "Experts"] as const).map((g) => (
        <div key={g} className="mt-3">
          <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">{g}</p>
          <div className="grid gap-1.5 sm:grid-cols-2">
            {DEMO_ACCOUNTS.filter((a) => a.group === g).map((a) => (
              <button key={a.email} type="button" aria-pressed={selected === a.email} aria-label={`Use demo account ${a.name} (${a.role})`}
                onClick={() => onPick(a.email, DEMO_PASSWORD)}
                className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-left transition-colors hover:border-primary focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-primary/20 aria-pressed:border-primary aria-pressed:bg-primary/5">
                <span className="block font-medium">{a.name}</span>
                <span className="block truncate text-xs text-muted">{a.email}</span>
                <Badge className="mt-1">{a.role}</Badge>
              </button>
            ))}
          </div>
        </div>
      ))}
    </Card>
  );
}
