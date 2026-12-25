import type { Metadata } from "next";
import { DatasetView } from "@/features/evals/evaluations";

export const metadata: Metadata = { title: "Evaluation dataset" };

export default function Page() {
  return <DatasetView />;
}
