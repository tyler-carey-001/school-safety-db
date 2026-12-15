import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import SearchPage from "./SearchPage.jsx";
import { searchSchools, searchSchoolsMap } from "../api.js";

vi.mock("../api.js", () => ({
  searchSchools: vi.fn(),
  searchSchoolsMap: vi.fn(),
}));

// Leaflet needs a real layout engine and canvas; jsdom has neither. The map's
// own behaviour is out of scope here — only what SearchPage hands it.
vi.mock("../components/SchoolMap.jsx", () => ({
  default: ({ schools }) => <div data-testid="school-map">{schools.length} pins</div>,
}));

const SCHOOLS = [
  {
    nces_school_id: "310000100001",
    name: "Lincoln High School",
    district_name: "Lincoln Public Schools",
    city: "Lincoln",
    state: "NE",
    safety_score: 81,
    scoreable: true,
  },
  {
    nces_school_id: "310000100002",
    name: "Lincoln Elementary",
    district_name: "Lincoln Public Schools",
    city: null,
    state: "NE",
    safety_score: null,
    scoreable: false,
  },
];

function LocationProbe() {
  const { search } = useLocation();
  return <output data-testid="location">{search}</output>;
}

function renderPage(url = "/") {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <SearchPage />
      <LocationProbe />
    </MemoryRouter>,
  );
}

const searchBox = () => screen.getByPlaceholderText("School, district, or city name…");

beforeEach(() => {
  vi.mocked(searchSchools).mockReset();
  vi.mocked(searchSchoolsMap).mockReset();
});

describe("SearchPage", () => {
  it("does not search until something is typed", () => {
    renderPage();
    expect(searchSchools).not.toHaveBeenCalled();
    expect(screen.queryByText(/matching school/)).not.toBeInTheDocument();
  });

  it("debounces typing into a single search and lists the results", async () => {
    vi.mocked(searchSchools).mockResolvedValue({ results: SCHOOLS, total: 2, has_more: false });
    const user = userEvent.setup();
    renderPage();

    await user.type(searchBox(), "Lincoln");

    expect(await screen.findByText("Lincoln High School")).toBeInTheDocument();
    expect(searchSchools).toHaveBeenCalledTimes(1);
    expect(searchSchools).toHaveBeenCalledWith("Lincoln", "", {
      limit: 50,
      offset: 0,
      level: "",
      sort: "relevance",
    });
    expect(screen.getByText("2 matching schools")).toBeInTheDocument();
    expect(screen.getByText("Lincoln Public Schools · Lincoln, NE")).toBeInTheDocument();
    expect(screen.getByText("81")).toBeInTheDocument();
    // unscoreable school shows a dash, not a number
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Lincoln High School/ })).toHaveAttribute(
      "href",
      "/schools/310000100001",
    );
  });

  it("uses the singular for a single match", async () => {
    vi.mocked(searchSchools).mockResolvedValue({ results: [SCHOOLS[0]], total: 1, has_more: false });
    renderPage("/?q=Lincoln%20High");
    expect(await screen.findByText("1 matching school")).toBeInTheDocument();
  });

  it("says 'Showing N of M' and loads the next page on demand", async () => {
    vi.mocked(searchSchools)
      .mockResolvedValueOnce({ results: [SCHOOLS[0]], total: 2, has_more: true })
      .mockResolvedValueOnce({ results: [SCHOOLS[1]], total: 2, has_more: false });
    const user = userEvent.setup();
    renderPage("/?q=Lincoln");

    expect(await screen.findByText("Showing 1 of 2 matching schools")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show 1 more" }));

    expect(await screen.findByText("Lincoln Elementary")).toBeInTheDocument();
    expect(searchSchools).toHaveBeenLastCalledWith("Lincoln", "", {
      limit: 50,
      offset: 1,
      level: "",
      sort: "relevance",
    });
    expect(screen.getByText("Lincoln High School")).toBeInTheDocument();
    expect(screen.getByText("2 matching schools")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /more/ })).not.toBeInTheDocument();
  });

  it("restores filters from the URL and searches immediately", async () => {
    vi.mocked(searchSchools).mockResolvedValue({ results: SCHOOLS, total: 2, has_more: false });
    renderPage("/?q=Lincoln&state=NE&level=high&sort=safest");

    expect(await screen.findByText("Lincoln High School")).toBeInTheDocument();
    expect(searchBox()).toHaveValue("Lincoln");
    expect(screen.getByRole("combobox", { name: "Grade level" })).toHaveValue("high");
    expect(screen.getByRole("combobox", { name: "Sort results" })).toHaveValue("safest");
    expect(searchSchools).toHaveBeenCalledWith("Lincoln", "NE", {
      limit: 50,
      offset: 0,
      level: "high",
      sort: "safest",
    });
  });

  it("re-searches and updates the URL when a filter changes", async () => {
    vi.mocked(searchSchools).mockResolvedValue({ results: SCHOOLS, total: 2, has_more: false });
    const user = userEvent.setup();
    renderPage("/?q=Lincoln");
    await screen.findByText("Lincoln High School");

    await user.selectOptions(screen.getByRole("combobox", { name: "Sort results" }), "least_safe");

    await waitFor(() =>
      expect(searchSchools).toHaveBeenLastCalledWith("Lincoln", "", {
        limit: 50,
        offset: 0,
        level: "",
        sort: "least_safe",
      }),
    );
    expect(screen.getByTestId("location")).toHaveTextContent("?q=Lincoln&sort=least_safe");
  });

  it("shows the no-results message when nothing matches", async () => {
    vi.mocked(searchSchools).mockResolvedValue({ results: [], total: 0, has_more: false });
    renderPage("/?q=zzzz");
    expect(await screen.findByText("No schools matched that search yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Map" })).not.toBeInTheDocument();
  });

  it("falls back to the no-results message when the API fails", async () => {
    vi.mocked(searchSchools).mockRejectedValue(
      Object.assign(new Error("Request failed: 500"), { status: 500 }),
    );
    renderPage("/?q=Lincoln");
    expect(await screen.findByText("No schools matched that search yet.")).toBeInTheDocument();
  });

  it("switches to the map and fetches every match's marker separately", async () => {
    vi.mocked(searchSchools).mockResolvedValue({ results: [SCHOOLS[0]], total: 3, has_more: true });
    vi.mocked(searchSchoolsMap).mockResolvedValue({
      markers: [{ nces_school_id: "a" }, { nces_school_id: "b" }],
      plotted: 2,
      total: 3,
      truncated: false,
    });
    const user = userEvent.setup();
    renderPage("/?q=Lincoln&state=NE");
    await screen.findByText("Lincoln High School");
    expect(searchSchoolsMap).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Map" }));

    expect(
      await screen.findByText("Mapping 2 of 3 matching schools (1 have no location on file)"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("school-map")).toHaveTextContent("2 pins");
    expect(searchSchoolsMap).toHaveBeenCalledWith("Lincoln", "NE", { level: "" });
    expect(screen.queryByText("Lincoln High School")).not.toBeInTheDocument();
  });

  it("tells the user when the map is capped", async () => {
    vi.mocked(searchSchools).mockResolvedValue({ results: [SCHOOLS[0]], total: 5, has_more: true });
    vi.mocked(searchSchoolsMap).mockResolvedValue({
      markers: [{}, {}],
      plotted: 2,
      total: 5,
      truncated: true,
    });
    const user = userEvent.setup();
    renderPage("/?state=NE");
    await screen.findByText("Lincoln High School");

    await user.click(screen.getByRole("button", { name: "Map" }));

    expect(
      await screen.findByText(
        "Showing the first 2 of 5 matching schools — narrow your search to map them all",
      ),
    ).toBeInTheDocument();
  });
});
