import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import AppShell from './layouts/AppShell'
import PortalShell from './layouts/PortalShell'
import LoginPage from './pages/LoginPage'
import ModuleList from './pages/ModuleList'
import TicketDetailPage from './pages/TicketDetailPage'
import DashboardPage from './features/dashboard/DashboardPage'
import CIDetailPage from './features/cmdb/CIDetailPage'
import ArticleDetailPage from './features/knowledge/ArticleDetailPage'
import CatalogPage from './features/catalog/CatalogPage'
import AssistantPage from './features/portal/AssistantPage'
import { MyRequestsPage, PortalKnowledgePage, PortalTicketDetailPage } from './features/portal/PortalPages'
import AdminPage from './features/admin/AdminPage'
import ReportsPage from './features/reports/ReportsPage'
import AIInsightsPage from './features/copilot/AIInsightsPage'
import { AlertsPage, ApprovalsPage, ChangeCalendarPage, RequestedItemsPage, TasksPage } from './features/workspace/WorkspacePages'
import { changeConfig, ciConfig, improvementConfig, incidentConfig, kbConfig, problemConfig, releaseConfig, requestConfig } from './features/moduleConfig'

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<AppShell />}>
          <Route index element={<DashboardPage />} />
          <Route path="incidents" element={<ModuleList config={incidentConfig} />} />
          <Route path="incidents/:id" element={<TicketDetailPage endpoint="/incidents" recordType="incident" />} />
          <Route path="requests" element={<ModuleList config={requestConfig} />} />
          <Route path="requests/:id" element={<TicketDetailPage endpoint="/requests" recordType="request" />} />
          <Route path="requested-items" element={<RequestedItemsPage />} />
          <Route path="tasks" element={<TasksPage />} />
          <Route path="approvals" element={<ApprovalsPage />} />
          <Route path="problems" element={<ModuleList config={problemConfig} />} />
          <Route path="problems/:id" element={<TicketDetailPage endpoint="/problems" recordType="problem" />} />
          <Route path="changes" element={<ModuleList config={changeConfig} />} />
          <Route path="changes/calendar" element={<ChangeCalendarPage />} />
          <Route path="changes/:id" element={<TicketDetailPage endpoint="/changes" recordType="change" />} />
          <Route path="improvements" element={<ModuleList config={improvementConfig} />} />
          <Route path="releases" element={<ModuleList config={releaseConfig} />} />
          <Route path="alerts" element={<AlertsPage />} />
          <Route path="reports" element={<ReportsPage />} />
          <Route path="ai-insights" element={<AIInsightsPage />} />
          <Route path="cmdb" element={<ModuleList config={ciConfig} />} />
          <Route path="cmdb/:id" element={<CIDetailPage />} />
          <Route path="knowledge" element={<ModuleList config={kbConfig} />} />
          <Route path="knowledge/:id" element={<ArticleDetailPage />} />
          <Route path="admin" element={<AdminPage />} />
        </Route>
        <Route path="/portal" element={<PortalShell />}>
          <Route index element={<CatalogPage />} />
          <Route path="my-requests" element={<MyRequestsPage />} />
          <Route path="requests/:id" element={<PortalTicketDetailPage endpoint="/requests" title="Service request" />} />
          <Route path="incidents/:id" element={<PortalTicketDetailPage endpoint="/incidents" title="Incident" />} />
          <Route path="knowledge" element={<PortalKnowledgePage />} />
          <Route path="assistant" element={<AssistantPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  )
}
