import type { Booking, QueueState, SlotPreference } from "./types";

const statusLabels: Record<QueueState, string> = {
  new: "Open", processing: "In progress", needs_attention: "Needs attention",
  booked: "Booked", handled: "Handled", unavailable: "Needs review",
};

export function queueStatus(state: QueueState, urgent: boolean) {
  return urgent && state === "needs_attention" ? "Urgent" : statusLabels[state];
}

export function bookingLabel(status: Booking["status"]) {
  return { booked: "Booking confirmed", awaiting_customer: "Awaiting customer", not_needed: "No booking needed" }[status];
}

export function pretty(value: string) {
  return value ? value.charAt(0).toUpperCase() + value.slice(1).replaceAll("_", " ") : "Unavailable";
}

export function dateLabel(slot: SlotPreference | null | undefined) {
  if (!slot) return "No time confirmed by the customer";
  const date = new Date(slot.date + "T12:00:00+05:30");
  return `${date.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Kolkata" })}, ${slot.window}`;
}

export function messageTime(iso: string) {
  return new Date(iso).toLocaleString("en-IN", {
    day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata",
  });
}
