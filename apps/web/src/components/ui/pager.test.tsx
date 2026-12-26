import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { Pager, useCursorPages } from "./pager";

/** Simulates a keyset-paged list of three pages: null -> "c1" -> "c2". */
function Harness() {
  const pages = useCursorPages();
  const next = { null: "c1", c1: "c2", c2: null }[String(pages.cursor) as "null" | "c1" | "c2"];
  const [resets, setResets] = useState(0);
  return (
    <>
      <p data-testid="cursor">{String(pages.cursor)}</p>
      <Pager pages={pages} nextCursor={next} />
      <button
        onClick={() => {
          pages.reset();
          setResets(resets + 1);
        }}
      >
        reset
      </button>
    </>
  );
}

describe("Pager", () => {
  it("walks forward with next cursors and back through the visited stack", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const cursor = () => screen.getByTestId("cursor").textContent;
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Next" }));
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(cursor()).toBe("c2");
    expect(screen.getByText("Page 3")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Previous" }));
    expect(cursor()).toBe("c1");
    await user.click(screen.getByRole("button", { name: "reset" }));
    expect(cursor()).toBe("null");
  });

  it("renders nothing when everything fits on one page", () => {
    const pages = {
      cursor: null,
      page: 1,
      hasPrevious: false,
      previous: () => {},
      next: () => {},
      reset: () => {},
    };
    const { container } = render(<Pager pages={pages} nextCursor={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
