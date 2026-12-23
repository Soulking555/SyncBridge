import { formatDuration, formatMoney, statusLabel } from "./format";

test("money is shown in rupees from paise", () => {
  expect(formatMoney(249900)).toBe("₹2,499.00");
  expect(formatMoney(12345678)).toBe("₹1,23,456.78");
});

test("durations are readable", () => {
  expect(formatDuration(42)).toBe("42 ms");
  expect(formatDuration(1840)).toBe("1.8 s");
  expect(formatDuration(null)).toBe("–");
});

test("statuses read as words", () => {
  expect(statusLabel("awaiting_payment")).toBe("Awaiting payment");
});
