import { lazy } from "react";
import { Navigate } from "react-router";
import { useApi } from "../lib/api";
import type { Meta } from "../lib/types";
import { Loading } from "../components/ui";

const Landing = lazy(() => import("../landing/landing"));

/** The front page presents the product, so only the demonstration shows it. A customer's installation opens on sign-in. */
export function Home() {
  const meta = useApi<Meta>("/meta");
  if (!meta.data && !meta.error) return <Loading />;
  return meta.data?.demo_mode ? <Landing /> : <Navigate to="/login" replace />;
}
