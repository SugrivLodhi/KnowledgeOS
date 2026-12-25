"use client";

import { useParams } from "next/navigation";
import { DocumentView } from "@/features/knowledge/document-detail";

export default function Page() {
  const { documentId } = useParams<{ documentId: string }>();
  return <DocumentView key={documentId} id={documentId} />;
}
