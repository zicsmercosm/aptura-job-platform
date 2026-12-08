"use client";
import { hashKey, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider, useTheme } from "next-themes";
import { useState } from "react";
import { Toaster } from "sonner";
import { MotionProvider } from "@/components/motion";
import { ApiError, getProjectScope, StaleScopeError } from "@/lib/api";

function ThemedToaster() {
  const { resolvedTheme } = useTheme();
  return (
    <Toaster
      richColors
      closeButton={false}
      position="top-right"
      theme={resolvedTheme === "dark" ? "dark" : "light"}
      toastOptions={{ className: "!rounded-lg !border !shadow-pop !font-sans !text-sm" }}
    />
  );
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 2_000,
            refetchOnWindowFocus: true,
            // Every cache entry belongs to the project it was fetched for, so data from one project is never served
            // under another (the switcher also clears the cache).
            queryKeyHashFn: (key) => hashKey([getProjectScope() ?? "-", ...key]),
            retry: (count, err) => !(err instanceof StaleScopeError) && !(err instanceof ApiError && err.status < 500) && count < 2,
          },
        },
      }),
  );
  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <QueryClientProvider client={client}>
        <MotionProvider>
          {children}
          <ThemedToaster />
        </MotionProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
