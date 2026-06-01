/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        brand: {
          50:  '#fff4ee',
          100: '#ffe4cc',
          200: '#ffc59a',
          300: '#ff9d5c',
          400: '#ff7a2f',
          500: '#ff6b35',
          600: '#e8521a',
          700: '#c03d10',
          800: '#9a3212',
          900: '#7c2d12',
        },
        surface: {
          900: '#0d0f14',
          800: '#13161f',
          700: '#1a1e2b',
          600: '#232838',
          500: '#2e3549',
        },
        elite: '#fbbf24',
        solid: '#22d3ee',
        marginal: '#a855f7',
        danger: '#f97316',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'monospace'],
      },
    },
  },
  plugins: [],
}
