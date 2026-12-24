import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Navigate, useLocation } from "react-router";
import { currentOrg, setCurrentOrg, useApi } from "./api";
import type { Me, Org, Role } from "./types";

const ORDER: Role[] = ["viewer", "operator", "engineer", "admin"];
interface Session { me: Me; org: Org; setOrg(id: string): void; site: string; setSite(id: string): void; can(role: Role): boolean }
const Ctx = createContext<Session | null>(null);
export const useSession = () => useContext(Ctx)!;

export function SessionProvider({ children }: { children: ReactNode }) {
  const { data: me, error, isPending, refetch } = useApi<Me>("/auth/me", { keep: false });
  const [orgId, set] = useState(currentOrg());
  const [site, setSiteState] = useState(localStorage.getItem("site") ?? "");
  const qc = useQueryClient();
  const loc = useLocation();
  const org = me?.organizations.find((o) => o.id === orgId) ?? me?.organizations[0];
  if (org && currentOrg() !== org.id) setCurrentOrg(org.id);

  useEffect(() => {
    // Any request that comes back 401 means the session ended elsewhere.
    return qc.getQueryCache().subscribe((e) => {
      if (e.type === "updated" && e.action.type === "error" && (e.action.error as { status?: number }).status === 401 && e.query.queryKey[1] !== "/auth/me") refetch();
    });
  }, [qc, refetch]);

  const value = useMemo<Session | null>(() => me && org ? {
    me, org, site,
    setOrg(id) { setCurrentOrg(id); set(id); setSiteState(""); localStorage.removeItem("site"); },
    setSite(id) { setSiteState(id); localStorage.setItem("site", id); },
    can: (role) => ORDER.indexOf(org.role) >= ORDER.indexOf(role),
  } : null, [me, org, site]);

  if (isPending) return <p className="sr" role="status">Loading</p>;
  if (error?.status === 401) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />;
  if (error) return <main style={{ padding: 40 }}><h1>The server is not responding</h1><p className="muted" style={{ margin: "8px 0 16px" }}>{error.message}</p><button className="btn" onClick={() => refetch()}>Try again</button></main>;
  if (!value) return <main style={{ padding: 40 }}><h1>No organization</h1><p className="muted">Your account is not a member of any organization. Ask an administrator to add you.</p></main>;
  return <Ctx value={value}>{children}</Ctx>;
}
