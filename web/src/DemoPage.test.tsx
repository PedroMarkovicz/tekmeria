import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { DemoPage } from "./DemoPage";
import type { AuditReport } from "./report";
import demo from "./test/fixtures/demo-report.json";

const DEMO = demo as AuditReport;

function sheet() {
  return within(screen.getByRole("region", { name: "Does the MMR vaccine cause autism?" }));
}

it("shows the answer without giving the results away", () => {
  render(<DemoPage report={DEMO} />);
  for (const claim of DEMO.claims) expect(sheet().getByText(claim.sentence)).toBeVisible();
  expect(sheet().getByText("Invented citation")).not.toBeVisible();
  expect(document.querySelector(".rows [class*=tint-]")).toBeNull();
});

it("explains every planted case in plain words once checked, and hides them again", async () => {
  const user = userEvent.setup();
  render(<DemoPage report={DEMO} />);
  await user.click(screen.getByRole("button", { name: "Check the citations" }));
  const titles = [...document.querySelectorAll(".note-title")].map((t) => t.textContent?.slice(2));
  expect(titles).toEqual([
    "Real citation",
    "Invented quote",
    "Invented citation",
    "Unusable citation",
    "Real citation, retracted paper",
    "No source",
  ]);
  expect(sheet().getByText("Invented citation")).toBeVisible();
  expect(sheet().getByRole("status")).toHaveTextContent(
    "Two of the five citations are real. One is to a retracted paper, and one sentence has no source.",
  );
  await user.click(screen.getByRole("button", { name: "Hide the results" }));
  expect(sheet().getByText("Invented citation")).not.toBeVisible();
});

it("shows what the paper really says beside an invented quote", () => {
  render(<DemoPage report={DEMO} />);
  const words = DEMO.claims[1].citations[0].closest_match!;
  expect(sheet().getByText(words, { selector: ".closest-words" })).toBeInTheDocument();
});

it("keeps one main landmark and one top-level heading around the nested report", () => {
  render(<DemoPage report={DEMO} />);
  expect(document.querySelectorAll("main")).toHaveLength(1);
  expect(document.querySelectorAll("h1")).toHaveLength(1);
  expect(screen.getByText(/Audit verdict:/)).toBeInTheDocument();
});
