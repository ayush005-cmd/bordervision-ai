import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({
  api: {
    listZones: vi.fn(),
    createZone: vi.fn(),
    updateZone: vi.fn(),
    deleteZone: vi.fn(),
    videoFrameUrl: (id) => `/api/videos/${id}/frame?index=0`,
  },
}));

import { api } from "../services/api";
import ZoneEditor from "./ZoneEditor";

const VIDEO = { id: 7, width: 640, height: 480 };
const ZONE = { id: 3, video_id: 7, name: "Gate", enabled: true, points: [[100, 100], [300, 100], [300, 300], [100, 300]] };

beforeEach(() => {
  vi.resetAllMocks();
  api.listZones.mockResolvedValue([]);
  api.videoFrameUrl = (id) => `/api/videos/${id}/frame?index=0`;
});

// jsdom has no layout: give the SVG a 640x480 box so client pixels equal video pixels
function sizeCanvas() {
  const svg = screen.getByTestId("zone-canvas");
  svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 640, height: 480, right: 640, bottom: 480 });
  return svg;
}
const clickAt = (svg, x, y) => fireEvent.click(svg, { clientX: x, clientY: y });

describe("ZoneEditor", () => {
  it("shows the empty state and the frame preview", async () => {
    render(<ZoneEditor video={VIDEO} />);
    expect(await screen.findByText(/No zones yet/)).toBeInTheDocument();
    expect(screen.getByAltText(/First video frame/)).toHaveAttribute("src", "/api/videos/7/frame?index=0");
  });

  it("lists existing zones with their polygon drawn", async () => {
    api.listZones.mockResolvedValue([ZONE]);
    render(<ZoneEditor video={VIDEO} />);
    expect(await screen.findByText("Gate")).toBeInTheDocument();
    expect(screen.getByText("(4 points)")).toBeInTheDocument();
    expect(screen.getByTestId("zone-poly-3")).toHaveAttribute("points", "100,100 300,100 300,300 100,300");
  });

  it("draws a polygon by clicking and saves video-pixel coordinates", async () => {
    api.createZone.mockResolvedValue({ ...ZONE, id: 9, name: "Zone 1", points: [[50, 60], [250, 60], [150, 200]] });
    render(<ZoneEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Draw zone/ }));
    const save = screen.getByRole("button", { name: "Save zone" });
    expect(save).toBeDisabled();
    const svg = sizeCanvas();
    clickAt(svg, 50, 60);
    clickAt(svg, 250, 60);
    expect(save).toBeDisabled(); // needs 3 points
    clickAt(svg, 150, 200);
    expect(save).toBeEnabled();
    fireEvent.click(save);
    await waitFor(() =>
      expect(api.createZone).toHaveBeenCalledWith(7, { name: "Zone 1", points: [[50, 60], [250, 60], [150, 200]] })
    );
    expect(await screen.findByTestId("zone-poly-9")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save zone" })).not.toBeInTheDocument();
  });

  it("scales clicks when the canvas is displayed smaller than the video", async () => {
    api.createZone.mockResolvedValue(ZONE);
    render(<ZoneEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Draw zone/ }));
    const svg = screen.getByTestId("zone-canvas");
    svg.getBoundingClientRect = () => ({ left: 10, top: 20, width: 320, height: 240 }); // half size, offset
    clickAt(svg, 10 + 160, 20 + 120); // centre -> (320, 240)
    clickAt(svg, 10 + 320, 20 + 240); // bottom-right -> (640, 480)
    clickAt(svg, 5, 5); // outside the box on the top-left -> clamped to (0, 0)
    fireEvent.click(screen.getByRole("button", { name: "Save zone" }));
    await waitFor(() =>
      expect(api.createZone).toHaveBeenCalledWith(7, { name: "Zone 1", points: [[320, 240], [640, 480], [0, 0]] })
    );
  });

  it("undo, clear and cancel work", async () => {
    render(<ZoneEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Draw zone/ }));
    const svg = sizeCanvas();
    clickAt(svg, 10, 10);
    clickAt(svg, 20, 20);
    expect(screen.getByTestId("vertex-1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Undo point" }));
    expect(screen.queryByTestId("vertex-1")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.queryByTestId("vertex-0")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: /Draw zone/ })).toBeInTheDocument();
    expect(api.createZone).not.toHaveBeenCalled();
  });

  it("shows the server's validation message and keeps the drawing", async () => {
    api.createZone.mockRejectedValue(new Error("The zone outline crosses itself. Order the points around the edge."));
    render(<ZoneEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Draw zone/ }));
    const svg = sizeCanvas();
    clickAt(svg, 0, 0); clickAt(svg, 100, 100); clickAt(svg, 100, 0); clickAt(svg, 0, 100);
    fireEvent.click(screen.getByRole("button", { name: "Save zone" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/crosses itself/);
    expect(screen.getByTestId("vertex-3")).toBeInTheDocument();
  });

  it("will not save without a name", async () => {
    render(<ZoneEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Draw zone/ }));
    const svg = sizeCanvas();
    clickAt(svg, 0, 0); clickAt(svg, 100, 0); clickAt(svg, 50, 90);
    fireEvent.change(screen.getByLabelText("Zone name"), { target: { value: "   " } });
    expect(screen.getByRole("button", { name: "Save zone" })).toBeDisabled();
  });

  it("edits a zone by dragging a vertex and saves the new points", async () => {
    api.listZones.mockResolvedValue([ZONE]);
    api.updateZone.mockResolvedValue({ ...ZONE, points: [[100, 100], [300, 100], [350, 320], [100, 300]] });
    render(<ZoneEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Gate" }));
    const svg = sizeCanvas();
    expect(screen.queryByTestId("zone-poly-3")).not.toBeInTheDocument(); // the edited zone is drawn as the draft
    fireEvent.pointerDown(screen.getByTestId("vertex-2"), { pointerId: 1 });
    fireEvent.pointerMove(svg, { clientX: 350, clientY: 320 });
    fireEvent.pointerUp(svg);
    fireEvent.pointerMove(svg, { clientX: 5, clientY: 5 }); // no drag any more: ignored
    fireEvent.click(screen.getByRole("button", { name: "Save zone" }));
    await waitFor(() =>
      expect(api.updateZone).toHaveBeenCalledWith(3, {
        name: "Gate", points: [[100, 100], [300, 100], [350, 320], [100, 300]],
      })
    );
    expect(await screen.findByTestId("zone-poly-3")).toHaveAttribute("points", "100,100 300,100 350,320 100,300");
  });

  it("clicking while editing does not add points", async () => {
    api.listZones.mockResolvedValue([ZONE]);
    render(<ZoneEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Gate" }));
    clickAt(sizeCanvas(), 5, 5);
    expect(screen.queryByTestId("vertex-4")).not.toBeInTheDocument();
  });

  it("toggles monitoring on a zone", async () => {
    api.listZones.mockResolvedValue([ZONE]);
    api.updateZone.mockResolvedValue({ ...ZONE, enabled: false });
    render(<ZoneEditor video={VIDEO} />);
    fireEvent.click(await screen.findByLabelText("Monitor Gate"));
    await waitFor(() => expect(api.updateZone).toHaveBeenCalledWith(3, { enabled: false }));
    await waitFor(() => expect(screen.getByLabelText("Monitor Gate")).not.toBeChecked());
  });

  it("deletes a zone only after confirmation", async () => {
    api.listZones.mockResolvedValue([ZONE]);
    api.deleteZone.mockResolvedValue(null);
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    render(<ZoneEditor video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Gate" }));
    expect(api.deleteZone).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete Gate" }));
    await waitFor(() => expect(api.deleteZone).toHaveBeenCalledWith(3));
    await waitFor(() => expect(screen.queryByText("Gate")).not.toBeInTheDocument());
    confirm.mockRestore();
  });

  it("reports a load failure", async () => {
    api.listZones.mockRejectedValue(new Error("Cannot reach the backend. Is the server running?"));
    render(<ZoneEditor video={VIDEO} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/Cannot reach the backend/);
  });

  it("shows a message when the preview frame fails to load", async () => {
    render(<ZoneEditor video={VIDEO} />);
    fireEvent.error(await screen.findByAltText(/First video frame/));
    expect(await screen.findByText(/preview frame could not be loaded/)).toBeInTheDocument();
  });
});
