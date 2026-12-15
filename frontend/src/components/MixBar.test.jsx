import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import MixBar from "./MixBar.jsx";

describe("MixBar", () => {
  it("shows an empty-state message when every category is zero", () => {
    render(<MixBar mix={{ serious: 0, moderate: 0, minor: 0 }} />);
    expect(screen.getByText("The school reported no incidents in any category.")).toBeInTheDocument();
    expect(screen.queryByText(/%$/)).not.toBeInTheDocument();
  });

  it("sizes each segment by its share of the total and labels it", () => {
    render(<MixBar mix={{ serious: 2, moderate: 3, minor: 5 }} />);
    expect(screen.getByText("20%")).toHaveStyle({ width: "20%" });
    expect(screen.getByText("30%")).toHaveStyle({ width: "30%" });
    expect(screen.getByText("50%")).toHaveStyle({ width: "50%" });
  });

  it("rounds the label but keeps the exact width", () => {
    render(<MixBar mix={{ serious: 1, moderate: 1, minor: 1 }} />);
    const segments = screen.getAllByText("33%");
    expect(segments).toHaveLength(3);
    expect(parseFloat(segments[0].style.width)).toBeCloseTo(33.333, 2);
  });

  it("drops the bar segment for a zero category and its legend entry", () => {
    render(<MixBar mix={{ serious: 0, moderate: 1, minor: 3 }} />);
    expect(screen.getByText("25%")).toBeInTheDocument();
    expect(screen.getByText("75%")).toBeInTheDocument();
    expect(screen.queryByText("0%")).not.toBeInTheDocument();
    expect(screen.queryByText(/Serious/)).not.toBeInTheDocument();
    expect(screen.getByText(/Share of the 4 incidents this school reported/)).toBeInTheDocument();
    expect(screen.getByText("Moderate · 1")).toBeInTheDocument();
    expect(screen.getByText("Minor / conduct · 3")).toBeInTheDocument();
  });
});
