/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        navy: {
          950: '#080d1a',
          900: '#0f1629',
          800: '#162040',
          700: '#1e2d4a',
        }
      }
    }
  },
  plugins: []
}
