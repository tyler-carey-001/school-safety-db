import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import MixBar, { mixPercents } from "./MixBar.jsx";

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

  it("makes the labels add up to 100 but keeps the exact width", () => {
    render(<MixBar mix={{ serious: 1, moderate: 1, minor: 1 }} />);
    // the spare point goes to the first category in a tie
    expect(screen.getByText("34%")).toBeInTheDocument();
    const segments = screen.getAllByText("33%");
    expect(segments).toHaveLength(2);
    expect(parseFloat(segments[0].style.width)).toBeCloseTo(33.333, 2);
  });

  it.each([
    [
      { serious: 1, moderate: 1, minor: 1 },
      { serious: 34, moderate: 33, minor: 33 },
    ],
    [
      { serious: 1, moderate: 1, minor: 4 },
      { serious: 17, moderate: 17, minor: 66 },
    ],
    [
      { serious: 0, moderate: 1, minor: 2 },
      { moderate: 33, minor: 67 },
    ],
    [{ serious: 5, moderate: 0, minor: 0 }, { serious: 100 }],
    [{ serious: 0, moderate: 0, minor: 0 }, {}],
  ])("mixPercents(%o) sums to 100", (mix, expected) => {
    expect(mixPercents(mix)).toEqual(expected);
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
