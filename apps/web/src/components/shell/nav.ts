import {
  Activity,
  BookOpen,
  Bot,
  Brain,
  FlaskConical,
  LayoutDashboard,
  MessagesSquare,
  Plug,
  ScrollText,
  Settings,
  Sparkles,
  Users,
  type LucideIcon,
} from "lucide-react";
import type { OrgCapability } from "@/lib/auth";

export interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  requires?: OrgCapability;
}

export const NAV: { section: string; items: NavItem[] }[] = [
  {
    section: "Workspace",
    items: [
      { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
      { href: "/knowledge", label: "Knowledge", icon: BookOpen },
      { href: "/assistants", label: "Assistants", icon: Sparkles },
      { href: "/chat", label: "Chat", icon: MessagesSquare },
      { href: "/agents", label: "Agent runs", icon: Bot },
      { href: "/memory", label: "Memory", icon: Brain },
    ],
  },
  {
    section: "Organization",
    items: [
      { href: "/workspaces", label: "Workspaces", icon: Users },
      { href: "/integrations", label: "Integrations", icon: Plug, requires: "integrations:manage" },
      { href: "/evaluations", label: "Evaluations", icon: FlaskConical },
      { href: "/admin", label: "Usage & activity", icon: Activity, requires: "usage:read" },
      { href: "/audit", label: "Audit log", icon: ScrollText, requires: "audit:read" },
      { href: "/settings", label: "Settings", icon: Settings },
    ],
  },
];
