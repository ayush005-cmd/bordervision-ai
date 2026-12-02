import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({
  api: { listVideos: vi.fn(), listAllAnalyses: vi.fn(), getZoneEvents: vi.fn(), getLineEvents: vi.fn(), getAnalysisResultsText: vi.fn(), analytics: vi.fn(), compareAnalyses: vi.fn(), report: vi.fn(),
    reportUrl: (id, f, p) => `/api/reports/${id}?format=${f}${p?.download ? "&download=true" : ""}`, analyticsExportUrl: (f, p) => `/api/analytics/export?format=${f}&q=${encodeURIComponent(JSON.stringify(p))}`, alertSnapshotUrl: (id) => `/api/alerts/${id}/snapshot` },
}));
import { api } from "../services/api";
import { analysis, analyticsData, compareData, reportData, video } from "../test/fixtures";
import { renderPage } from "../test/render";
import AnalyticsPage from "./AnalyticsPage";

const a1 = analysis({ id: 1, zones_used: [{ id: 1, name: "Gate", points: [] }, { id: 2, name: "Yard", points: [] }], lines_used: [{ id: 1, name: "Fence", points: [] }] });
const a2 = analysis({ id: 2, video_id: 2 });
const lastParams = () => api.analytics.mock.lastCall[0];
const kpi = (label) => within(screen.getByTestId(`kpi-${label.toLowerCase().replace(/\s+/g, "-")}`)).getByTestId("kpi-value");
const console_ = async () => within(await screen.findByTestId("analytics-console"));

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  api.reportUrl = (id, f, p) => `/api/reports/${id}?format=${f}${p?.download ? "&download=true" : ""}`;
  api.analyticsExportUrl = (f, p) => `/api/analytics/export?format=${f}&q=${encodeURIComponent(JSON.stringify(p))}`;
  api.alertSnapshotUrl = (id) => `/api/alerts/${id}/snapshot`;
  api.listVideos.mockResolvedValue([video(), video({ id: 2, original_name: "yard.mp4" })]);
  api.listAllAnalyses.mockResolvedValue([a2, a1]);
  api.getZoneEvents.mockResolvedValue({ total: 0, stored: 0, events: [] });
  api.getLineEvents.mockResolvedValue({ total: 0, stored: 0, events: [] });
  api.analytics.mockResolvedValue(analyticsData());
});

describe("Analytics console (M9)", () => {
  it("renders all seven KPIs from the server numbers", async () => {
    renderPage(<AnalyticsPage />);
    await console_();
    for (const [l, v] of [["Total Analyses", "1"], ["Total Detections", "90"], ["Unique Tracks", "4"], ["Zone Events", "7"], ["Line Crossings", "4"], ["Alerts", "11"], ["Incidents", "1"]]) expect(kpi(l)).toHaveTextContent(v);
  });

  it("shows detection, tracking, zone, line, alert, incident and performance sections with real values", async () => {
    renderPage(<AnalyticsPage />);
    const c = await console_();
    for (const t of ["Class distribution", "Unique tracks by class", "Detection activity", "Track activity", "Entries vs exits", "Zone ranking", "Crossings by line and direction", "Direction distribution", "Alerts by severity", "Alert status", "Alerts by type", "Alerts over video time", "Operator response"]) expect(c.getByText(t)).toBeInTheDocument();
    expect(c.getByTestId("class-share")).toHaveTextContent("person 77.8%");
    const zones = within(c.getByTestId("zone-ranking")).getAllByRole("row");
    expect(zones[1]).toHaveTextContent("Gate");
    expect(zones[1]).toHaveTextContent("1.5");
    expect(within(c.getByTestId("performance-table")).getByText("#1")).toBeInTheDocument();
    expect(c.getByTestId("weighted-fps")).toHaveTextContent("30");
    expect(c.getByTestId("incident-table")).toHaveTextContent("Gate activity");
    expect(c.getByTestId("alert-response")).toHaveTextContent("median 4 s");
    expect(c.getAllByTestId("chart-legend").length).toBeGreaterThanOrEqual(3);
  });

  it("shows key insights exactly as the server produced them, and says so when there are none", async () => {
    renderPage(<AnalyticsPage />);
    const ins = within(await screen.findByTestId("insights"));
    expect(ins.getAllByRole("listitem").map((l) => l.textContent)).toEqual(expect.arrayContaining([expect.stringContaining("Person was the most frequently detected class"), expect.stringContaining("Warning alerts accounted for 4 of 11")]));
    api.analytics.mockResolvedValue(analyticsData({ insights: [] }));
    renderPage(<AnalyticsPage />);
    expect((await screen.findAllByText("No insights are supported by the current data."))[0]).toBeInTheDocument();
  });

  it("sends every filter to the backend and refreshes the numbers", async () => {
    renderPage(<AnalyticsPage />);
    await console_();
    fireEvent.change(screen.getByLabelText("Video"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Zone"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Line"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Object class"), { target: { value: "person" } });
    fireEvent.change(screen.getByLabelText("Alert severity"), { target: { value: "warning" } });
    fireEvent.change(screen.getByLabelText("Alert status"), { target: { value: "resolved" } });
    fireEvent.change(screen.getByLabelText("Analysis created"), { target: { value: "24" } });
    api.analytics.mockResolvedValue(analyticsData({ kpis: { ...analyticsData().kpis, alerts: 4 } }));
    fireEvent.change(screen.getByLabelText("Analysis scope"), { target: { value: "1" } });
    await waitFor(() => expect(lastParams()).toMatchObject({ video_id: "2", zone_id: "1", line_id: "1", class_name: "person", severity: "warning", status: "resolved", analysis_id: "1" }));
    expect(Date.parse(lastParams().created_from)).toBeLessThan(Date.now());
    await waitFor(() => expect(kpi("Alerts")).toHaveTextContent("4"));
    fireEvent.click(screen.getByText("Reset filters"));
    await waitFor(() => expect(lastParams()).not.toHaveProperty("severity"));
  });

  it("offers only filters the backend supports (video, zone, line, class, severity, status, creation period, bucket)", async () => {
    renderPage(<AnalyticsPage />);
    await console_();
    const bar = within(screen.getByTestId("analytics-filters"));
    for (const l of ["Video", "Zone", "Line", "Object class", "Alert severity", "Alert status", "Analysis created"]) expect(bar.getByLabelText(l)).toBeInTheDocument();
    expect(bar.getByLabelText("Zone").textContent).toMatch(/Gate.*Yard/);
    expect(bar.queryByLabelText("Timeline bucket")).toBeNull();               // only for a single analysis
    fireEvent.change(screen.getByLabelText("Analysis scope"), { target: { value: "1" } });
    fireEvent.change(await screen.findByLabelText("Timeline bucket"), { target: { value: "5" } });
    await waitFor(() => expect(lastParams()).toMatchObject({ analysis_id: "1", bucket_s: "5" }));
  });

  it("timelines show video-time buckets for one analysis and a prompt otherwise", async () => {
    api.analytics.mockResolvedValue(analyticsData({ timeline: null, scope: { ...analyticsData().scope, single_analysis_id: null } }));
    renderPage(<AnalyticsPage />);
    const c = await console_();
    expect(c.getAllByText(/Select a single analysis \(Scope\)/).length).toBeGreaterThanOrEqual(5);
    renderPage(<AnalyticsPage />);       // timeline present
    api.analytics.mockResolvedValue(analyticsData());
    fireEvent.change((await screen.findAllByLabelText("Analysis scope"))[1], { target: { value: "1" } });
    await waitFor(() => expect(screen.getAllByText(/Video time, 5-second buckets \(not wall-clock\)/).length).toBeGreaterThanOrEqual(1));
  });

  it("explains the three time bases", async () => {
    renderPage(<AnalyticsPage />);
    const t = await screen.findByTestId("time-basis");
    expect(t).toHaveTextContent(/Video time/); expect(t).toHaveTextContent(/Analysis creation time/); expect(t).toHaveTextContent(/Wall-clock/);
  });

  it("shows server notes (e.g. capped events) as notices", async () => {
    api.analytics.mockResolvedValue(analyticsData({ notes: ["Some analyses produced more events than the database stores; totals are exact."] }));
    renderPage(<AnalyticsPage />);
    expect(await screen.findByTestId("analytics-notes")).toHaveTextContent(/more events than the database stores/);
  });

  it("shows a loading skeleton, then an empty state when nothing matches", async () => {
    let resolve;
    api.analytics.mockReturnValue(new Promise((r) => { resolve = r; }));
    renderPage(<AnalyticsPage />);
    expect(await screen.findByTestId("analytics-loading")).toBeInTheDocument();
    resolve(analyticsData({ kpis: { analyses: 0, detections: 0, unique_tracks: 0, zone_events: 0, line_crossings: 0, alerts: 0, incidents: 0 } }));
    expect(await screen.findByText("No finished analyses match these filters")).toBeInTheDocument();
    expect(screen.queryByTestId("analytics-console")).toBeNull();
  });

  it("shows an error with retry", async () => {
    api.analytics.mockRejectedValueOnce(new Error("Cannot reach the backend. Is the server running?"));
    renderPage(<AnalyticsPage />);
    expect(await screen.findByText(/Cannot reach the backend/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByTestId("analytics-console")).toBeInTheDocument();
  });

  it("shows empty chart states instead of invented data (no zones/lines/alerts)", async () => {
    const d = analyticsData();
    api.analytics.mockResolvedValue(analyticsData({ zones: { ...d.zones, rows: [], total_entries: 0, total_exits: 0 }, lines: { ...d.lines, rows: [], total: 0, a_to_b: 0, b_to_a: 0, a_to_b_percent: null, by_class: [] },
      alerts: { ...d.alerts, total: 0, by_status: { new: 0, acknowledged: 0, resolved: 0 }, by_severity: { normal: 0, warning: 0, critical: 0 }, by_type: [], by_zone: [], by_line: [], by_class: [] }, incidents: { ...d.incidents, total: 0, items: [] } }));
    renderPage(<AnalyticsPage />);
    const c = await console_();
    expect(c.getByText("No zone data in this scope.")).toBeInTheDocument();
    expect(c.getByText(/No incidents in this scope/)).toBeInTheDocument();
    expect(c.getAllByText("No data yet.").length).toBeGreaterThan(3);
  });

  it("keeps the previous stored-totals charts below the new console", async () => {
    renderPage(<AnalyticsPage />);
    expect(await screen.findByTestId("stored-totals-heading")).toBeInTheDocument();
    expect(await screen.findByText("Detections by class")).toBeInTheDocument();
  });
});

describe("Compare analyses", () => {
  it("needs two different completed analyses, then shows differences, percentages and notes", async () => {
    api.compareAnalyses.mockResolvedValue(compareData());
    renderPage(<AnalyticsPage />);
    const panel = within(await screen.findByTestId("compare-panel"));
    const btn = panel.getByRole("button", { name: "Compare" });
    expect(btn).toBeDisabled();
    fireEvent.change(panel.getByLabelText("Analysis A"), { target: { value: "1" } });
    fireEvent.change(panel.getByLabelText("Analysis B"), { target: { value: "1" } });
    expect(btn).toBeDisabled();
    expect(panel.getByRole("status")).toHaveTextContent("Choose two different analyses");
    fireEvent.change(panel.getByLabelText("Analysis B"), { target: { value: "2" } });
    fireEvent.click(btn);
    await waitFor(() => expect(api.compareAnalyses).toHaveBeenCalledWith("1", "2"));
    const t = within(await panel.findByTestId("compare-table"));
    const det = t.getByText("Total detections").closest("tr");
    expect(det).toHaveTextContent("82"); expect(det).toHaveTextContent("104"); expect(det).toHaveTextContent("+22"); expect(det).toHaveTextContent("+26.8%");
    expect(t.getByText("Unique tracks").closest("tr")).toHaveTextContent("n/a");            // incomparable metric is not faked
    expect(t.getByText("Incidents").closest("tr").querySelector("td:last-child")).toHaveTextContent("—");   // % undefined when A is 0
    expect(panel.getByText(/different videos/)).toBeInTheDocument();
    expect(within(panel.getByTestId("compare-normalised")).getByText("Detections per minute")).toBeInTheDocument();
  });

  it("explains when fewer than two completed analyses exist, and surfaces server errors", async () => {
    api.listAllAnalyses.mockResolvedValue([a1]);
    renderPage(<AnalyticsPage />);
    expect(await screen.findByText(/At least two completed analyses are needed/)).toBeInTheDocument();
  });

  it("shows the server's reason when a comparison is refused", async () => {
    api.compareAnalyses.mockRejectedValue(new Error("Analysis 2 is stopped; only completed analyses can be compared."));
    renderPage(<AnalyticsPage />);
    const panel = within(await screen.findByTestId("compare-panel"));
    fireEvent.change(panel.getByLabelText("Analysis A"), { target: { value: "1" } });
    fireEvent.change(panel.getByLabelText("Analysis B"), { target: { value: "2" } });
    fireEvent.click(panel.getByRole("button", { name: "Compare" }));
    expect(await panel.findByRole("alert")).toHaveTextContent(/only completed analyses/);
  });
});

describe("Reports and exports", () => {
  it("generates a report preview with summary, findings, evidence and limitations", async () => {
    api.report.mockResolvedValue(reportData());
    renderPage(<AnalyticsPage />);
    const panel = within(await screen.findByTestId("report-panel"));
    fireEvent.change(panel.getByLabelText("Report analysis"), { target: { value: "1" } });
    fireEvent.click(panel.getByRole("button", { name: "Generate report" }));
    await waitFor(() => expect(api.report).toHaveBeenCalledWith("1"));
    const sum = within(await panel.findByTestId("report-summary"));
    for (const [k, v] of [["Detections", "90"], ["Alerts", "11"], ["Processing FPS", "30"]]) expect(sum.getByText(k).nextSibling).toHaveTextContent(v);
    expect(panel.getByTestId("report-findings")).toHaveTextContent("Warning alerts accounted for 4 of 11");
    expect(panel.getByTestId("report-limitations")).toHaveTextContent(/no live CCTV/);
    expect(panel.getByRole("img", { name: /Evidence for alert 3/ })).toHaveAttribute("src", "/api/alerts/3/snapshot");
    expect(panel.getByText(/gate\.mp4 · 64x48/)).toBeInTheDocument();
  });

  it("offers real download links for the PDF, JSON and CSV reports and the filtered analytics export", async () => {
    renderPage(<AnalyticsPage />);
    const panel = within(await screen.findByTestId("report-panel"));
    fireEvent.change(panel.getByLabelText("Report analysis"), { target: { value: "1" } });
    const dl = within(panel.getByTestId("report-downloads"));
    expect(dl.getByRole("link", { name: /PDF report/ })).toHaveAttribute("href", "/api/reports/1?format=pdf");
    expect(dl.getByRole("link", { name: /Report JSON/ })).toHaveAttribute("href", "/api/reports/1?format=json&download=true");
    expect(dl.getByRole("link", { name: /Report CSV/ })).toHaveAttribute("href", "/api/reports/1?format=csv");
    fireEvent.change(screen.getByLabelText("Alert severity"), { target: { value: "warning" } });
    const ex = within(panel.getByTestId("export-downloads"));
    await waitFor(() => expect(ex.getByRole("link", { name: "Analytics CSV" }).getAttribute("href")).toContain("format=csv"));
    expect(decodeURIComponent(ex.getByRole("link", { name: "Analytics JSON" }).getAttribute("href"))).toContain('"severity":"warning"');
  });

  it("pre-selects the scoped analysis and shows report errors", async () => {
    api.report.mockRejectedValue(new Error("A report can only be generated for a finished analysis."));
    renderPage(<AnalyticsPage />);
    await console_();
    fireEvent.change(screen.getByLabelText("Analysis scope"), { target: { value: "1" } });
    const panel = within(screen.getByTestId("report-panel"));
    await waitFor(() => expect(panel.getByLabelText("Report analysis")).toHaveValue("1"));
    fireEvent.click(panel.getByRole("button", { name: "Generate report" }));
    expect(await panel.findByRole("alert")).toHaveTextContent(/finished analysis/);
  });
});

describe("responsive and theme behaviour", () => {
  it("the filter bar collapses behind a toggle on small screens", async () => {
    renderPage(<AnalyticsPage />);
    await console_();
    const toggle = screen.getByRole("button", { name: /Filters/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
  });

  it("charts use theme tokens only: no hard-coded colours in the analytics components", async () => {
    const { readFileSync } = await import("node:fs");
    const { resolve } = await import("node:path");
    for (const f of ["components/analytics/AnalyticsConsole.jsx", "components/analytics/ComparePanel.jsx", "components/analytics/ReportPanel.jsx", "pages/AnalyticsPage.jsx"]) {
      const src = readFileSync(resolve(process.cwd(), "src", f), "utf8");
      expect(src, f).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(/);
    }
  });
});
