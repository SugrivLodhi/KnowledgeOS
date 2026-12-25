import type { Metadata } from "next";
import { RunView } from "@/features/evals/evaluations";

export const metadata: Metadata = { title: "Evaluation run" };

export default function Page() {
  return <RunView />;
}
