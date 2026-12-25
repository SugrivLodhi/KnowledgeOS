import type { Metadata } from "next";
import { CompareView } from "@/features/evals/evaluations";

export const metadata: Metadata = { title: "Compare runs" };

export default function Page() {
  return <CompareView />;
}
