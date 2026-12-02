import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Badge, EmptyState, ErrorState, KpiCard, Modal, Segmented, ToastProvider, useToast } from "./index";

afterEach(() => vi.useRealTimers());

describe("ui kit", () => {
  it("Badge applies its tone class", () => {
    render(<Badge tone="danger">bad</Badge>);
    expect(screen.getByText("bad")).toHaveClass("badge", "badge-danger");
  });
  it("EmptyState and ErrorState render their messages; retry is wired", () => {
    const retry = vi.fn();
    render(<><EmptyState title="Nothing here">Hint</EmptyState><ErrorState message="Oops" onRetry={retry} /></>);
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Oops");
  });
  it("KpiCard shows a skeleton while loading", () => {
    const { rerender } = render(<KpiCard label="Things" value={5} loading />);
    expect(screen.queryByTestId("kpi-value")).not.toBeInTheDocument();
    rerender(<KpiCard label="Things" value={5} />);
    expect(screen.getByTestId("kpi-value")).toHaveTextContent("5");
  });
  it("Segmented reports selection", () => {
    const onChange = vi.fn();
    render(<Segmented label="x" value="a" onChange={onChange} options={[{ value: "a", label: "A" }, { value: "b", label: "B" }]} />);
    expect(screen.getByRole("tab", { name: "A" })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: "B" }));
    expect(onChange).toHaveBeenCalledWith("b");
  });
  it("Modal closes on Escape and scrim click, and is hidden when closed", () => {
    const onClose = vi.fn();
    const { rerender } = render(<Modal open={false} onClose={onClose} title="T">body</Modal>);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    rerender(<Modal open onClose={onClose} title="T">body</Modal>);
    expect(screen.getByRole("dialog", { name: "T" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(screen.getByTestId("modal-scrim"));
    expect(onClose).toHaveBeenCalledTimes(2);
  });
  it("toasts appear, can be dismissed and expire", () => {
    vi.useFakeTimers();
    function Btn() { const t = useToast(); return <button onClick={() => t.success("Saved!")}>go</button>; }
    render(<ToastProvider><Btn /></ToastProvider>);
    fireEvent.click(screen.getByText("go"));
    expect(screen.getByText("Saved!")).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(4000); });
    expect(screen.queryByText("Saved!")).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("go"));
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("Saved!")).not.toBeInTheDocument();
  });
  it("useToast is a safe no-op without a provider", () => {
    function Btn() { const t = useToast(); return <button onClick={() => t.error("x")}>go</button>; }
    render(<Btn />);
    expect(() => fireEvent.click(screen.getByText("go"))).not.toThrow();
  });
});
