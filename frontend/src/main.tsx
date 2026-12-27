import { StrictMode, lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import "@fontsource-variable/mona-sans/wdth.css";
import "@fontsource/b612-mono/400.css";
import "./styles.css";
import { SessionProvider } from "./lib/session";
import { Loading, Toasts } from "./components/ui";
import { Shell } from "./components/shell";
import Login from "./pages/login";
import Setup from "./pages/setup";
import { Home } from "./pages/home";

const Overview = lazy(() => import("./pages/overview"));
const InsightsPage = lazy(() => import("./pages/insights"));
const Monitoring = lazy(() => import("./pages/monitoring"));
const Devices = lazy(() => import("./pages/devices"));
const DevicePage = lazy(() => import("./pages/device"));
const DeviceForm = lazy(() => import("./pages/device-form"));
const Integrations = lazy(() => import("./pages/integrations"));
const IntegrationPage = lazy(() => import("./pages/integration"));
const Events = lazy(() => import("./pages/events"));
const Incidents = lazy(() => import("./pages/incidents"));
const IncidentPage = lazy(() => import("./pages/incident"));
const Investigations = lazy(() => import("./pages/investigations"));
const InvestigationPage = lazy(() => import("./pages/investigation"));
const Reports = lazy(() => import("./pages/reports"));
const Manuals = lazy(() => import("./pages/manuals"));
const ManualPage = lazy(() => import("./pages/manual"));
const ReportPage = lazy(() => import("./pages/report"));
const Service = lazy(() => import("./pages/service"));
const RequestPage = lazy(() => import("./pages/request"));
const Notifications = lazy(() => import("./pages/notifications"));
const Settings = lazy(() => import("./pages/settings"));
const NotFound = lazy(() => import("./pages/not-found"));

const client = new QueryClient({ defaultOptions: { queries: { staleTime: 2000, refetchOnWindowFocus: true } } });

createRoot(document.getElementById("root")!).render(
  <StrictMode><QueryClientProvider client={client}><BrowserRouter>
    <Suspense fallback={<Loading />}><Routes>
      <Route path="/" element={<Home />} />
      <Route path="/setup" element={<Setup />} />
      <Route path="/login" element={<Login />} />
      <Route path="/app" element={<SessionProvider><Shell /></SessionProvider>}>
        <Route index element={<Overview />} />
        <Route path="insights" element={<InsightsPage />} />
        <Route path="monitoring" element={<Navigate to="live" replace />} />
        <Route path="monitoring/:tab" element={<Monitoring />} />
        <Route path="devices" element={<Devices />} />
        <Route path="devices/new" element={<DeviceForm />} />
        <Route path="devices/:id" element={<DevicePage />} />
        <Route path="devices/:id/edit" element={<DeviceForm />} />
        <Route path="integrations" element={<Integrations />} />
        <Route path="integrations/:id" element={<IntegrationPage />} />
        <Route path="events" element={<Events />} />
        <Route path="incidents" element={<Incidents />} />
        <Route path="incidents/:id" element={<IncidentPage />} />
        <Route path="investigations" element={<Investigations />} />
        <Route path="investigations/:id" element={<InvestigationPage />} />
        <Route path="reports" element={<Reports />} />
        <Route path="reports/:id" element={<ReportPage />} />
        <Route path="manuals" element={<Manuals />} />
        <Route path="manuals/:id" element={<ManualPage />} />
        <Route path="service" element={<Service />} />
        <Route path="service/:id" element={<RequestPage />} />
        <Route path="notifications" element={<Navigate to="inbox" replace />} />
        <Route path="notifications/:tab" element={<Notifications />} />
        <Route path="settings" element={<Navigate to="organization" replace />} />
        <Route path="settings/:tab" element={<Settings />} />
        <Route path="*" element={<NotFound />} />
      </Route>
      <Route path="*" element={<NotFound />} />
    </Routes></Suspense><Toasts />
  </BrowserRouter></QueryClientProvider></StrictMode>,
);
