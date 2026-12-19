/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        canvas: "#090b10",
        surface: "#111520",
        elevated: "#171c2b",
        border: "#232a3b",
        qdrant: {
          DEFAULT: "#dc244c",
          light: "#f43f5e",
          dim: "#dc244c22",
        },
      },
    },
  },
  plugins: [],
};
