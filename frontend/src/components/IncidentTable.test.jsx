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
    ).toEqual(["TYPE OF INCIDENT", "REPORTED BY SCHOOL", "SEVERITY"]);
    // header row + 5 data rows (blank categories are shown, not dropped)
    expect(within(table).getAllByRole("row")).toHaveLength(6);
  });

  it("shows label, count and the short tier name in each row", () => {
    render(<IncidentTable rows={ROWS} />);
    const cells = (label) =>
      within(screen.getByText(label).closest("tr"))
        .getAllByRole("cell")
        .map((td) => td.textContent);
    expect(cells("Physical attack with weapon")).toEqual(["2", "Serious"]);
    expect(cells("Fights")).toEqual(["14", "Moderate"]);
    expect(screen.getByRole("rowheader", { name: "Fights" })).toBeInTheDocument();
  });

  it("keeps a real zero count", () => {
    render(<IncidentTable rows={ROWS} />);
    const row = screen.getByText("Vandalism").closest("tr");
    expect(within(row).getByText("0")).toBeInTheDocument();
    expect(within(row).getByText("Minor")).toBeInTheDocument();
  });

  it("shows a blank category as 'no figure', never as a zero", () => {
    render(<IncidentTable rows={ROWS} />);
    for (const label of ["Hate crimes", "Threats"]) {
      const row = screen.getByText(label).closest("tr");
      expect(within(row).getByText("no figure")).toBeInTheDocument();
      expect(within(row).queryByText("0")).not.toBeInTheDocument();
    }
    expect(screen.queryByText("null")).not.toBeInTheDocument();
  });

  it("says that a zero is what the school reported", () => {
    render(<IncidentTable rows={ROWS} />);
    expect(screen.getByText(/A 0 means the school reported none/)).toBeInTheDocument();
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

  it("renders duplicate labels as separate rows and no badge for an unknown tier", () => {
    render(
      <IncidentTable
        rows={[
          { code: "a", label: "Threats", count: 1, tier: "serious" },
          { code: "b", label: "Threats", count: 2, tier: null },
        ]}
      />,
    );
    expect(screen.getAllByRole("rowheader", { name: "Threats" })).toHaveLength(2);
    expect(screen.getAllByText("Serious")).toHaveLength(1);
    const lastCell = screen.getAllByRole("row")[2].lastElementChild;
    expect(lastCell).toBeEmptyDOMElement();
  });
});
