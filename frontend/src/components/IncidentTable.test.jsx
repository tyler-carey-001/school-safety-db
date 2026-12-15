import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import IncidentTable from "./IncidentTable.jsx";

const ROWS = [
  { label: "Physical attack with weapon", count: 2, tier: "serious" },
  { label: "Fights", count: 14, tier: "moderate" },
  { label: "Vandalism", count: 0, tier: "minor" },
  { label: "Hate crimes", count: null, tier: "serious" },
  { label: "Threats", tier: "moderate" },
];

describe("IncidentTable", () => {
  it("renders a header and one row per category with a count", () => {
    render(<IncidentTable rows={ROWS} />);
    const table = screen.getByRole("table");
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((th) => th.textContent),
    ).toEqual(["CATEGORY", "COUNT", "TIER"]);
    // header row + 3 data rows
    expect(within(table).getAllByRole("row")).toHaveLength(4);
  });

  it("shows label, count and the short tier name in each row", () => {
    render(<IncidentTable rows={ROWS} />);
    const cells = (label) =>
      within(screen.getByText(label).closest("tr"))
        .getAllByRole("cell")
        .map((td) => td.textContent);
    expect(cells("Physical attack with weapon")).toEqual(["Physical attack with weapon", "2", "Serious"]);
    expect(cells("Fights")).toEqual(["Fights", "14", "Moderate"]);
  });

  it("keeps a real zero count", () => {
    render(<IncidentTable rows={ROWS} />);
    const row = screen.getByText("Vandalism").closest("tr");
    expect(within(row).getByText("0")).toBeInTheDocument();
    expect(within(row).getByText("Minor")).toBeInTheDocument();
  });

  it("hides categories the source does not collect (null or missing count)", () => {
    render(<IncidentTable rows={ROWS} />);
    expect(screen.queryByText("Hate crimes")).not.toBeInTheDocument();
    expect(screen.queryByText("Threats")).not.toBeInTheDocument();
    expect(screen.queryByText("null")).not.toBeInTheDocument();
  });

  it("shows an empty state when there are no rows", () => {
    render(<IncidentTable rows={[]} />);
    expect(screen.getByText("No incident categories reported for this school year.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("shows the empty state when every category is uncollected", () => {
    render(<IncidentTable rows={[{ label: "Hate crimes", count: null, tier: "serious" }]} />);
    expect(screen.getByText("No incident categories reported for this school year.")).toBeInTheDocument();
  });
});
