import type { Config } from "tailwindcss";

// Same shape as the Meridian console (teal + gold on a warm neutral), renamed for ClaimSense.
const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        cs: {
          DEFAULT: "#0D9488",
          deep: "#0F766E",
          darkest: "#0B2E2A",
          gold: "#C8A04E",
          bg: "#F6F7F5",
          ink: "#0F1A17",
          muted: "#64748B",
          line: "#E6E9E6",
        },
      },
      boxShadow: {
        card: "0 1px 2px 0 rgb(15 26 23 / 0.04), 0 1px 3px 0 rgb(15 26 23 / 0.06)",
      },
    },
  },
  plugins: [],
};
export default config;
