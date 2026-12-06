"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { api, ApiError, post } from "@/lib/api";
import type { Me } from "@/lib/types";

export function useMe() {
  return useQuery<Me | null>({
    queryKey: ["me"],
    queryFn: async () => {
      try {
        return await api<Me>("/auth/me");
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    staleTime: 60_000,
  });
}

export function homeFor(me: Me) {
  return me.roles.includes("ops") || me.roles.includes("admin") ? "/ops" : "/expert";
}

/** Client-side guard for a workspace. The API enforces permissions regardless. */
export function useRequireRole(role: "expert" | "ops") {
  const { data: me, isLoading } = useMe();
  const router = useRouter();
  const qc = useQueryClient();
  const allowed = !!me && (role === "ops" ? me.roles.some((r) => r === "ops" || r === "admin") : me.roles.includes("expert"));
  useEffect(() => {
    if (isLoading) return;
    // Session ended without sign-out: drop cached data so the next person on this browser never sees it.
    if (!me) { qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" }); router.replace(`/login?next=${encodeURIComponent(window.location.pathname)}`); }
    else if (!allowed) router.replace(homeFor(me));
  }, [me, isLoading, allowed, router, qc]);
  return { me, ready: allowed };
}

export function useLogout() {
  const qc = useQueryClient();
  const router = useRouter();
  return async () => {
    await post("/auth/logout");
    qc.clear();
    router.push("/login");
  };
}
