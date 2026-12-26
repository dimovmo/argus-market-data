export const fmt = (n: number) =>
  n.toLocaleString("en-US", { maximumFractionDigits: 8 });
export const stamp = (s: string | number) =>
  new Date(s).toISOString().slice(0, 16).replace("T", " ");
export const providerName = (name: string) =>
  name.charAt(0).toUpperCase() + name.slice(1);
