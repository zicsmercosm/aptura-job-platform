"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, Field, Input, Modal, PageHeader, Spinner, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";

type T = { id: string; name: string; version: number; is_current: boolean; sha256: string; created_at: string; body: string };

export default function Contracts() {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["contracts"], queryFn: () => api<T[]>("/ops/contracts") });
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<T | null>(null);
  const current = data?.find((t) => t.is_current);
  const [name, setName] = useState("");
  const [body, setBody] = useState("");
  const publish = useMutation({
    mutationFn: () => post("/ops/contracts", { name, body }),
    onSuccess: () => { toast.success("New MSA version published. Experts who signed an older version will be asked to re-sign."); setOpen(false); qc.invalidateQueries({ queryKey: ["contracts"] }); },
    onError: (e) => toast.error((e as Error).message),
  });
  const startNew = () => { setName(current?.name ?? "Master Services Agreement"); setBody(current?.body ?? ""); setOpen(true); };
  return (
    <>
      <PageHeader title="Contract templates" subtitle="Versioned MSA. Each signature records the exact version and its hash." actions={<Button onClick={startNew}>Publish new version</Button>} />
      {isLoading ? <Spinner /> : (
        <div className="space-y-3">
          {data?.map((t) => (
            <Card key={t.id} className="flex items-center justify-between gap-4">
              <div>
                <p className="font-medium">{t.name} <span className="text-muted">v{t.version}</span> {t.is_current && <Badge tone="success">Current</Badge>}</p>
                <p className="text-xs text-muted">Published {dateTime(t.created_at)} · sha256 {t.sha256.slice(0, 12)}…</p>
              </div>
              <Button variant="secondary" size="sm" onClick={() => setView(t)}>View</Button>
            </Card>
          ))}
        </div>
      )}
      <Modal open={!!view} onClose={() => setView(null)} title={`${view?.name} v${view?.version}`}>
        <pre className="max-h-[60vh] overflow-auto whitespace-pre-wrap text-sm">{view?.body}</pre>
      </Modal>
      <Modal open={open} onClose={() => setOpen(false)} title="Publish new MSA version">
        <div className="space-y-4">
          <Field label="Name" htmlFor="cname"><Input id="cname" value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Body" htmlFor="cbody" hint="Minimum 50 characters. Published versions can't be edited."><Textarea id="cbody" rows={14} value={body} onChange={(e) => setBody(e.target.value)} /></Field>
          <div className="flex justify-end gap-2"><Button variant="secondary" onClick={() => setOpen(false)}>Cancel</Button><Button loading={publish.isPending} disabled={body.length < 50 || name.length < 3} onClick={() => publish.mutate()}>Publish</Button></div>
        </div>
      </Modal>
    </>
  );
}
