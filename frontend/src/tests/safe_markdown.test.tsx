import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { SafeMarkdown } from "../components/SafeMarkdown";
import { SourcesDrawer } from "../components/SourcesDrawer";

describe("SafeMarkdown XSS Guard & Citations Drawer", () => {
  it("blocks raw HTML/script tags and javascript:/http: links while keeping https:// links", () => {
    const md = [
      'Safe report: [Apple PER](https://www.apple.com/environment/)',
      'Bad link: [Click](javascript:alert(1))',
      'Insecure link: [Http](http://example.com)',
      '<script>window.__xss=true</script>',
    ].join("\n\n");

    const { container } = render(<SafeMarkdown content={md} />);

    const validLink = screen.getByRole("link", { name: "Apple PER" });
    expect(validLink).toHaveAttribute("href", "https://www.apple.com/environment/");
    expect(validLink).toHaveAttribute("rel", "noopener noreferrer");

    expect(screen.queryByRole("link", { name: "Click" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Http" })).not.toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
  });

  it("turns inline [1] markers into clickable citation pills and renders SourcesDrawer", async () => {
    const user = userEvent.setup();
    const onCit = vi.fn();

    render(
      <>
        <SafeMarkdown
          content="iPhone 17 uses 30% recycled material [1]."
          onCitationClick={onCit}
        />
        <SourcesDrawer
          isOpen={true}
          highlightedIndex={1}
          onClose={() => {}}
          citations={[
            {
              index: 1,
              document_title: "iPhone 17 Product Environmental Report",
              model_name: "iPhone 17",
              release_year: 2025,
              page_number: 2,
              section_title: "Materials",
              snippet: "Over 30 percent recycled content across the device.",
              source_url: "https://www.apple.com/environment/pdf/iPhone_17_PER.pdf",
            },
          ]}
        />
      </>
    );

    const pill = screen.getByRole("button", { name: "View source citation 1" });
    expect(pill.parentElement).toHaveClass("whitespace-nowrap");
    expect(pill.parentElement?.textContent).toBe("[1].");
    await user.click(pill);
    expect(onCit).toHaveBeenCalledWith(1);

    expect(screen.getByText("Grounded Sources (1)")).toBeInTheDocument();
    expect(screen.getByText("Page 2")).toBeInTheDocument();
    expect(screen.getByText(/Over 30 percent recycled content/)).toBeInTheDocument();
  });

  it("renders comma-separated grouped inline citations as clickable pills", async () => {
    const user = userEvent.setup();
    const onCit = vi.fn();

    render(<SafeMarkdown content="Compact boxes [1, 8, 10]." onCitationClick={onCit} />);

    const pill1 = screen.getByRole("button", { name: "View source citation 1" });
    const pill8 = screen.getByRole("button", { name: "View source citation 8" });
    const pill10 = screen.getByRole("button", { name: "View source citation 10" });

    expect(pill1.parentElement).toHaveClass("whitespace-nowrap");
    expect(pill1.parentElement).toBe(pill8.parentElement);
    expect(pill10.parentElement?.textContent).toBe("[1][8][10].");

    await user.click(pill1);
    await user.click(pill8);
    await user.click(pill10);
    expect(onCit).toHaveBeenNthCalledWith(1, 1);
    expect(onCit).toHaveBeenNthCalledWith(2, 8);
    expect(onCit).toHaveBeenNthCalledWith(3, 10);
  });
});
