"use client";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Assessment, Project } from "@/lib/types";

export const useAssessments = () => useQuery({ queryKey: ["assessments"], queryFn: () => api<Assessment[]>("/ops/assessments") });
export const useProjects = () => useQuery({ queryKey: ["projects"], queryFn: () => api<Project[]>("/ops/projects"), refetchInterval: 5000 });
export const usePools = () => useQuery({ queryKey: ["pools"], queryFn: () => api<{ id: string; name: string }[]>("/ops/pools") });
