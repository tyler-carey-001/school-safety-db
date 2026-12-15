import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ScoreChip from "./ScoreChip.jsx";
import { T } from "../styles/tokens.js";

describe("ScoreChip", () => {
  it("shows a high score in the safe colour", () => {
    render(<ScoreChip score={82} scoreable />);
    expect(screen.getByText("82")).toHaveStyle({ color: T.safe });
  });

  it("shows a mid score in the caution colour", () => {
    render(<ScoreChip score={45} scoreable />);
    expect(screen.getByText("45")).toHaveStyle({ color: T.caution });
  });

  it("shows a low score in the serious colour", () => {
    render(<ScoreChip score={44} scoreable />);
    expect(screen.getByText("44")).toHaveStyle({ color: T.serious });
  });

  it("renders a score of 0 rather than treating it as missing", () => {
    render(<ScoreChip score={0} scoreable />);
    expect(screen.getByText("0")).toHaveStyle({ color: T.serious });
  });

  it("hides the number and greys out when the school is not scoreable", () => {
    render(<ScoreChip score={91} scoreable={false} />);
    expect(screen.queryByText("91")).not.toBeInTheDocument();
    const chip = screen.getByText("No score");
    expect(chip).toHaveStyle({ color: T.gray, fontSize: "12px" });
    expect(chip).toHaveAccessibleName("No score: not enough data");
  });

  it("rounds the score for display and for the label", () => {
    render(<ScoreChip score={81.6} scoreable />);
    expect(screen.getByText("82")).toHaveAccessibleName("Safety score 82 out of 100");
  });

  it("treats a scoreable flag with no number as no score", () => {
    render(<ScoreChip score={null} scoreable />);
    const chip = screen.getByText("No score");
    expect(chip).toHaveStyle({ color: T.gray });
    expect(chip).toHaveAccessibleName("No score: not enough data");
  });
});
