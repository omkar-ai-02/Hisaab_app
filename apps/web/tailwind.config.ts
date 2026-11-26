/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        // Brand palette — earthy, accessible, high contrast
        brand: {
          navy:   '#1E3A5F',
          saffron:'#FF6B00',
          cream:  '#F5F0E8',
          green:  '#2D7D46',
          red:    '#C0392B',
        },
      },
      fontFamily: {
        sans: ['Noto Sans', 'system-ui', 'sans-serif'],
        devanagari: ['Noto Sans Devanagari', 'system-ui', 'sans-serif'],
      },
      // Large tap targets for low-literacy users
      minHeight: { 'tap': '56px' },
      minWidth:  { 'tap': '56px' },
    },
  },
  plugins: [],
}
