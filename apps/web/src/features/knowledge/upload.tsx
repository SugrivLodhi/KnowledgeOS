"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Upload } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Checkbox, Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import { useOrgKey } from "@/lib/queries";
import type { UploadResult } from "@/lib/types";
import { cn, formatBytes } from "@/lib/utils";

export const ACCEPTED = ".pdf,.docx,.txt,.md,.markdown,.csv,.html,.htm,.json";
const MAX_BYTES = 50 * 1024 * 1024;

export function validateFile(file: File): string | null {
  const ext = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
  if (!ACCEPTED.split(",").includes(ext)) return `${file.name}: unsupported file type`;
  if (file.size > MAX_BYTES) return `${file.name}: larger than 50 MB`;
  if (file.size === 0) return `${file.name}: file is empty`;
  return null;
}

interface Item {
  name: string;
  size: number;
  state: "uploading" | "done" | "error";
  message?: string;
}

export function DocumentUploader({ kbId }: { kbId: string }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [items, setItems] = useState<Item[]>([]);
  const [tags, setTags] = useState("");
  const [restricted, setRestricted] = useState(false);
  const qc = useQueryClient();
  const org = useOrgKey();

  async function uploadFiles(files: File[]) {
    for (const file of files) {
      const invalid = validateFile(file);
      if (invalid) {
        setItems((prev) => [{ name: file.name, size: file.size, state: "error", message: invalid }, ...prev]);
        continue;
      }
      setItems((prev) => [{ name: file.name, size: file.size, state: "uploading" }, ...prev]);
      const form = new FormData();
      form.append("file", file);
      if (tags.trim()) form.append("tags", tags);
      if (restricted) form.append("restricted", "true");
      try {
        const res = await api<UploadResult>(`/knowledge-bases/${kbId}/documents`, { method: "POST", form });
        setItems((prev) =>
          prev.map((i) =>
            i.name === file.name && i.state === "uploading"
              ? {
                  ...i,
                  state: "done",
                  message: res.created_new_version ? "new version queued" : "queued for indexing",
                }
              : i,
          ),
        );
      } catch (e) {
        const message = e instanceof ApiError ? e.message : "Upload failed";
        setItems((prev) =>
          prev.map((i) =>
            i.name === file.name && i.state === "uploading" ? { ...i, state: "error", message } : i,
          ),
        );
        toast.error(message);
      }
    }
    void qc.invalidateQueries({ queryKey: [org, "documents", kbId] });
    void qc.invalidateQueries({ queryKey: [org, "kb", kbId] });
  }

  return (
    <div className="grid gap-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          void uploadFiles(Array.from(e.dataTransfer.files));
        }}
        className={cn(
          "flex flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed p-6 text-center transition-colors",
          dragging ? "border-primary bg-primary/5" : "border-border",
        )}
      >
        <Upload className="size-6 text-muted-foreground" />
        <p className="text-sm">Drag files here or</p>
        <Button type="button" variant="outline" size="sm" onClick={() => inputRef.current?.click()}>
          Choose files
        </Button>
        <p className="text-xs text-muted-foreground">
          PDF, DOCX, TXT, Markdown, HTML, CSV, JSON · up to 50 MB
        </p>
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPTED}
          className="sr-only"
          aria-label="Upload documents"
          data-testid="file-input"
          onChange={(e) => {
            void uploadFiles(Array.from(e.target.files ?? []));
            e.target.value = "";
          }}
        />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Input
          placeholder="Tags (comma separated, optional)"
          value={tags}
          onChange={(e) => setTags(e.target.value)}
          className="max-w-xs"
          aria-label="Tags for uploaded documents"
        />
        <Checkbox
          id="restricted-upload"
          label="Restricted (only explicitly granted users)"
          checked={restricted}
          onChange={(e) => setRestricted(e.target.checked)}
        />
      </div>
      {items.length > 0 && (
        <ul className="grid gap-1 text-sm" aria-live="polite">
          {items.map((i, idx) => (
            <li
              key={`${i.name}-${idx}`}
              className="flex items-center justify-between gap-2 rounded-md border px-3 py-1.5"
            >
              <span className="truncate">
                {i.name} <span className="text-muted-foreground">({formatBytes(i.size)})</span>
              </span>
              <span
                className={cn(
                  "text-xs",
                  i.state === "error"
                    ? "text-destructive"
                    : i.state === "done"
                      ? "text-emerald-600"
                      : "text-muted-foreground",
                )}
              >
                {i.state === "uploading" ? "uploading…" : i.message}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
