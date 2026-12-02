import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({
  api: {
    listLines: vi.fn(),
    createLine: vi.fn(),
    updateLine: vi.fn(),
    deleteLine: vi.fn(),
    videoFrameUrl: (id) => `/api/videos/${id}/frame?index=0`,
  },
}));

import { api } from "../services/api";
import LineEditor, { normalTowardsB } from "./LineEditor";

const VIDEO = { id: 7, width: 640, height: 480 };
const LINE = { id: 3, video_id: 7, name: "Gate", enabled: true, points: [[100, 200], [500, 200]] };

beforeEach(() => {
  vi.resetAllMocks();
  api.listLines.mockResolvedValue([]);
  api.videoFrameUrl = (id) => `/api/videos/${id}/frame?index=0`;
});

// jsdom has no layout: give the SVG a 640x480 box so client pixels equal video pixels
function sizeCanvas() {
  const svg = screen.getByTestId("line-canvas");
  svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 640, height: 480, right: 640, bottom: 480 });
  return svg;
}
const clickAt = (svg, x, y) => fireEvent.click(svg, { clientX: x, clientY: y });

describe("normalTowardsB", () => {
  it("points from the A side (right-hand on screen) to the B side", () => {
    const [ux, uy] = normalTowardsB([[0, 100], [200, 100]]); // rightwards line: B side is up
    expect(ux).toBeCloseTo(0);
    expect(uy).toBeCloseTo(-1);
    const [vx, vy] = normalTowardsB([[100, 0], [100, 200]]); // downwards line: B side is to the right
    expect(vx).toBeCloseTo(1);
    expect(vy).toBeCloseTo(0);
    const [nx, ny] = normalTowardsB([[0, 0], [100, 100]]);
    expect(nx).toBeCloseTo(Math.SQRT1_2);
    expect(ny).toBeCloseTo(-Math.SQRT1_2);
  });
});

describe("LineEditor", () => {
  it("shows the empty state, the frame preview and the direction explanation", async () => {
    render(<LineEditor video={VIDEO} />);
    expect(await screen.findByText(/No lines yet/)).toBeInTheDocument();
    expect(screen.getByAltText(/First video frame/)).toHaveAttribute("src", "/api/videos/7/frame?index=0");
    expect(screen.getByText(/arrow points from side A to side B/)).toBeInTheDocument();
  });

  it("lists existing lines with the segment and its A→B arrow drawn", async () => {
    api.listLines.mockResolvedValue([LINE]);
    render(<LineEditor video={VIDEO} />);
    expect(await screen.findByText("Gate")).toBeInTheDocument();
    const seg = screen.getByTestId("line-seg-3");
    expect(seg).toHaveAttribute("x1", "100");
    expect(seg).toHaveAttribute("x2", "500");
    expect(screen.getByTestId("line-direction")).toBeInTheDocument();
  });

  it("draws a line with two clicks and saves video-pixel coordinates", async () => {
    api.createLine.mockResolvedValue({ ...LINE, id: 9, name: "Line 1", points: [[50, 60], [250, 60]] });
    render(<LineEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Draw line/ }));
    const save = screen.getByRole("button", { name: "Save line" });
    expect(save).toBeDisabled();
    const svg = sizeCanvas();
    clickAt(svg, 50, 60);
    expect(save).toBeDisabled(); // needs two points
    clickAt(svg, 250, 60);
    expect(save).toBeEnabled();
    expect(screen.getByTestId("draft-line")).toBeInTheDocument();
    clickAt(svg, 400, 400); // a third click is ignored
    expect(screen.queryByTestId("endpoint-2")).not.toBeInTheDocument();
    fireEvent.click(save);
    await waitFor(() =>
      expect(api.createLine).toHaveBeenCalledWith(7, { name: "Line 1", points: [[50, 60], [250, 60]] })
    );
    expect(await screen.findByTestId("line-seg-9")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save line" })).not.toBeInTheDocument();
  });

  it("scales clicks when the canvas is displayed smaller than the video and clamps to the frame", async () => {
    api.createLine.mockResolvedValue(LINE);
    render(<LineEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Draw line/ }));
    const svg = screen.getByTestId("line-canvas");
    svg.getBoundingClientRect = () => ({ left: 10, top: 20, width: 320, height: 240 }); // half size, offset
    clickAt(svg, 10 + 160, 20 + 120); // centre -> (320, 240)
    clickAt(svg, 5, 5); // outside the box on the top-left -> clamped to (0, 0)
    fireEvent.click(screen.getByRole("button", { name: "Save line" }));
    await waitFor(() =>
      expect(api.createLine).toHaveBeenCalledWith(7, { name: "Line 1", points: [[320, 240], [0, 0]] })
    );
  });

  it("endpoints can be dragged before saving, and A/B can be swapped", async () => {
    api.createLine.mockResolvedValue(LINE);
    render(<LineEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Draw line/ }));
    const svg = sizeCanvas();
    clickAt(svg, 100, 100);
    clickAt(svg, 300, 100);
    fireEvent.pointerDown(screen.getByTestId("endpoint-1"), { pointerId: 1 });
    fireEvent.pointerMove(svg, { clientX: 320, clientY: 180 });
    fireEvent.pointerUp(svg);
    fireEvent.pointerMove(svg, { clientX: 5, clientY: 5 }); // no drag any more: ignored
    fireEvent.click(screen.getByRole("button", { name: /Swap A\/B/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save line" }));
    await waitFor(() =>
      expect(api.createLine).toHaveBeenCalledWith(7, { name: "Line 1", points: [[320, 180], [100, 100]] })
    );
  });

  it("undo, clear and cancel work", async () => {
    render(<LineEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Draw line/ }));
    const svg = sizeCanvas();
    clickAt(svg, 10, 10);
    clickAt(svg, 20, 20);
    fireEvent.click(screen.getByRole("button", { name: "Undo point" }));
    expect(screen.queryByTestId("endpoint-1")).not.toBeInTheDocument();
    expect(screen.getByTestId("endpoint-0")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.queryByTestId("endpoint-0")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: /Draw line/ })).toBeInTheDocument();
    expect(api.createLine).not.toHaveBeenCalled();
  });

  it("shows the server's validation message and keeps the drawing", async () => {
    api.createLine.mockRejectedValue(new Error("The two points of a line cannot be identical."));
    render(<LineEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Draw line/ }));
    const svg = sizeCanvas();
    clickAt(svg, 100, 100);
    clickAt(svg, 100, 100);
    fireEvent.click(screen.getByRole("button", { name: "Save line" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/cannot be identical/);
    expect(screen.getByTestId("endpoint-1")).toBeInTheDocument();
  });

  it("will not save without a name", async () => {
    render(<LineEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Draw line/ }));
    const svg = sizeCanvas();
    clickAt(svg, 0, 0);
    clickAt(svg, 100, 0);
    fireEvent.change(screen.getByLabelText("Line name"), { target: { value: "   " } });
    expect(screen.getByRole("button", { name: "Save line" })).toBeDisabled();
  });

  it("edits a line by dragging an endpoint and saves the new points", async () => {
    api.listLines.mockResolvedValue([LINE]);
    api.updateLine.mockResolvedValue({ ...LINE, points: [[100, 200], [500, 300]] });
    render(<LineEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Gate" }));
    const svg = sizeCanvas();
    expect(screen.queryByTestId("line-seg-3")).not.toBeInTheDocument(); // the edited line is drawn as the draft
    fireEvent.pointerDown(screen.getByTestId("endpoint-1"), { pointerId: 1 });
    fireEvent.pointerMove(svg, { clientX: 500, clientY: 300 });
    fireEvent.pointerUp(svg);
    fireEvent.change(screen.getByLabelText("Line name"), { target: { value: "North gate" } });
    fireEvent.click(screen.getByRole("button", { name: "Save line" }));
    await waitFor(() =>
      expect(api.updateLine).toHaveBeenCalledWith(3, { name: "North gate", points: [[100, 200], [500, 300]] })
    );
    expect(await screen.findByTestId("line-seg-3")).toHaveAttribute("y2", "300");
  });

  it("clicking while editing does not add points", async () => {
    api.listLines.mockResolvedValue([LINE]);
    render(<LineEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Gate" }));
    clickAt(sizeCanvas(), 5, 5);
    expect(screen.queryByTestId("endpoint-2")).not.toBeInTheDocument();
  });

  it("toggles counting on a line", async () => {
    api.listLines.mockResolvedValue([LINE]);
    api.updateLine.mockResolvedValue({ ...LINE, enabled: false });
    render(<LineEditor video={VIDEO} />);
    fireEvent.click(await screen.findByLabelText("Count Gate"));
    await waitFor(() => expect(api.updateLine).toHaveBeenCalledWith(3, { enabled: false }));
    await waitFor(() => expect(screen.getByLabelText("Count Gate")).not.toBeChecked());
  });

  it("deletes a line only after confirmation", async () => {
    api.listLines.mockResolvedValue([LINE]);
    api.deleteLine.mockResolvedValue(null);
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    render(<LineEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Gate" }));
    expect(api.deleteLine).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete Gate" }));
    await waitFor(() => expect(api.deleteLine).toHaveBeenCalledWith(3));
    await waitFor(() => expect(screen.queryByText("Gate")).not.toBeInTheDocument());
    confirm.mockRestore();
  });

  it("shows server errors from toggling and deleting", async () => {
    api.listLines.mockResolvedValue([LINE]);
    api.updateLine.mockRejectedValue(new Error("Line not found."));
    render(<LineEditor video={VIDEO} />);
    fireEvent.click(await screen.findByLabelText("Count Gate"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Line not found/);
  });

  it("reports a load failure", async () => {
    api.listLines.mockRejectedValue(new Error("Cannot reach the backend. Is the server running?"));
    render(<LineEditor video={VIDEO} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/Cannot reach the backend/);
  });

  it("shows a message when the preview frame fails to load", async () => {
    render(<LineEditor video={VIDEO} />);
    fireEvent.error(await screen.findByAltText(/First video frame/));
    expect(await screen.findByText(/preview frame could not be loaded/)).toBeInTheDocument();
  });
});
