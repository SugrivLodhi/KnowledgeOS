/** Money is integer paise end to end (as Razorpay expects); format only for display. */
const inr = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});

export function formatPaise(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return "—";
  return inr.format(paise / 100);
}

export function formatLimit(n: number | null | undefined, unit = ""): string {
  if (n === null || n === undefined) return "Unlimited";
  const compact = n >= 1_000_000 ? `${n / 1_000_000}M` : n >= 1_000 ? `${n / 1_000}k` : String(n);
  return unit ? `${compact} ${unit}` : compact;
}

/** 0..100 for a meter; null limit means unlimited (no bar). */
export function meterPercent(used: number, limit: number | null | undefined): number | null {
  if (limit === null || limit === undefined || limit <= 0) return null;
  return Math.min(100, Math.round((used / limit) * 100));
}

export function daysUntil(iso: string | null | undefined, now: number = Date.now()): number | null {
  if (!iso) return null;
  return Math.max(0, Math.ceil((Date.parse(iso) - now) / 86_400_000));
}
