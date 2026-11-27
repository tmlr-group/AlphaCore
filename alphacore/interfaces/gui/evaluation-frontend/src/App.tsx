import {
  BrowserRouter,
  Routes,
  Route,
  useNavigate,
  useLocation,
} from "react-router-dom";
import { ConfigProvider, theme, Layout, Menu, App as AntdApp } from "antd";
import {
  DashboardOutlined,
  ExperimentOutlined,
  PlusCircleOutlined,
  BarChartOutlined,
} from "@ant-design/icons";
import RunsListPage from "./pages/RunsListPage";
import RunDetailPage from "./pages/RunDetailPage";
import ComparePage from "./pages/ComparePage";
import JobsPage from "./pages/JobsPage";
import NewJobPage from "./pages/NewJobPage";
import AnalysisPage from "./pages/AnalysisPage";
import ResearchPage from "./pages/ResearchPage";
import Session from "./workspace/Session";
import { useWorkspace } from "./workspace/useWorkspace";
import AssistantPage from "./pages/AssistantPage";
import StudioPage from "./pages/StudioPage";
import MonitoringPage from "./pages/MonitoringPage";
import GovernancePage from "./pages/GovernancePage";

const { Header, Content } = Layout;

function NavHeader() {
  const navigate = useNavigate();
  const location = useLocation();
  const { capability } = useWorkspace();
  const scoped = capability?.workspace.profile === "authenticated";

  const currentKey =
    ["/studio", "/monitoring", "/governance", "/assistant"].find((path) =>
      location.pathname.startsWith(path),
    ) ??
    (location.pathname.startsWith("/jobs/new")
      ? "/jobs/new"
      : location.pathname.startsWith("/jobs")
        ? "/jobs"
        : location.pathname.startsWith("/research")
          ? "/research"
          : location.pathname.startsWith("/analysis")
            ? "/analysis"
            : "/");

  return (
    <Header
      style={{
        display: "flex",
        alignItems: "center",
        background: "linear-gradient(90deg, #0a1628 0%, #001529 100%)",
        padding: "8px 16px",
        flexWrap: "wrap",
        gap: 12,
        height: "auto",
        minHeight: 56,
        borderBottom: "1px solid rgba(255,255,255,0.06)",
      }}
    >
      <span
        style={{
          color: "#fff",
          fontSize: 24,
          fontWeight: 700,
          whiteSpace: "nowrap",
          letterSpacing: "-0.3px",
          fontFamily: "'Inter', sans-serif",
        }}
      >
        AlphaDiana
      </span>
      <Menu
        theme="dark"
        mode="horizontal"
        selectedKeys={[currentKey]}
        onClick={({ key }) => navigate(key)}
        style={{
          flex: 1,
          minWidth: 0,
          background: "transparent",
          borderBottom: "none",
          fontFamily: "'Inter', sans-serif",
          fontSize: 14,
          fontWeight: 500,
        }}
        items={[
          { key: "/", icon: <DashboardOutlined />, label: "Results" },
          { key: "/research", icon: <ExperimentOutlined />, label: "Research" },
          { key: "/studio", label: "Studio" },
          { key: "/assistant", label: "Assistant" },
          { key: "/monitoring", label: "Monitoring" },
          { key: "/governance", label: "Workspace" },
          { key: "/analysis", icon: <BarChartOutlined />, label: "Analyze" },
          { key: "/jobs", icon: <ExperimentOutlined />, label: "Jobs" },
          { key: "/jobs/new", icon: <PlusCircleOutlined />, label: "New Eval" },
        ].filter(
          (item) =>
            !scoped || !["/analysis", "/jobs", "/jobs/new"].includes(item.key),
        )}
      />
      <Session />
    </Header>
  );
}

export default function App() {
  return (
    <ConfigProvider
      theme={{
        algorithm: theme.defaultAlgorithm,
        token: {
          colorPrimary: "#1677ff",
          fontFamily:
            "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
          fontSize: 14,
          borderRadius: 8,
          colorBgContainer: "#ffffff",
          colorBgLayout: "#f0f2f5",
        },
        components: {
          Table: { fontSize: 13 },
          Statistic: { titleFontSize: 13 },
        },
      }}
    >
      <AntdApp>
        <BrowserRouter>
          <Layout style={{ minHeight: "100vh" }}>
            <NavHeader />
            <Content style={{ padding: "20px 24px", background: "#f0f2f5" }}>
              <Routes>
                <Route path="/" element={<RunsListPage />} />
                <Route path="/runs/:runId" element={<RunDetailPage />} />
                <Route path="/compare" element={<ComparePage />} />
                <Route path="/research" element={<ResearchPage />} />
                <Route path="/studio" element={<StudioPage />} />
                <Route path="/assistant" element={<AssistantPage />} />
                <Route path="/monitoring" element={<MonitoringPage />} />
                <Route path="/governance" element={<GovernancePage />} />
                <Route path="/analysis" element={<AnalysisPage />} />
                <Route path="/jobs" element={<JobsPage />} />
                <Route path="/jobs/new" element={<NewJobPage />} />
              </Routes>
            </Content>
          </Layout>
        </BrowserRouter>
      </AntdApp>
    </ConfigProvider>
  );
}
