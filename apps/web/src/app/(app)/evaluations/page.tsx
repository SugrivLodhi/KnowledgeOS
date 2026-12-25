import type { Metadata } from "next";
import { EvaluationsView } from "@/features/evals/evaluations";

export const metadata: Metadata = { title: "Evaluations" };

export default function Page() {
  return <EvaluationsView />;
}
