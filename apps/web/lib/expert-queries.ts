"use client";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Application, Membership, Profile } from "@/lib/types";

export type Onboarding = {
  ready: boolean; has_accepted_application: boolean; offer: string;
  offers: { id: string; status: string; rate: string | null; currency: string; rate_unit: string; terms: string; expires_at: string | null; created_at: string }[];
  identity: { status: string; reason: string | null; document_type: string | null; provider_label: string };
  msa: { status: string; template: { id: string; name: string; version: number; body: string } | null; consent_text: string; full_name: string };
  blockers: { code: string; message: string }[];
};

const POLL = 4_000; // cross-portal changes show up within seconds

export const useProfile = () => useQuery({ queryKey: ["profile"], queryFn: () => api<Profile>("/me/profile"), refetchInterval: POLL });
export const useApplications = () => useQuery({ queryKey: ["applications"], queryFn: () => api<Application[]>("/me/applications"), refetchInterval: POLL });
export const useOnboarding = () => useQuery({ queryKey: ["onboarding"], queryFn: () => api<Onboarding>("/me/onboarding"), refetchInterval: POLL });
export const useMyProjects = () => useQuery({ queryKey: ["my-projects"], queryFn: () => api<Membership[]>("/me/projects"), refetchInterval: POLL });
