/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        bg: '#0A0F0B',
        panel: '#121810',
        'panel-alt': '#0D120D',
        'row-hover': '#141B12',
        border: {
          subtle: '#1D251A',
          strong: '#232B20',
        },
        text: {
          primary: '#F2F5EE',
          secondary: '#9AA692',
          muted: '#65705F',
        },
        accent: {
          DEFAULT: '#C8FF3D',
          hover: '#E4FF8E',
        },
        draw: '#3A4034',
        loss: '#FF5C5C',
        info: '#6FA8FF',
        amber: '#E8C84A',
      },
      fontFamily: {
        display: ['"Space Grotesk"', 'sans-serif'],
        body: ['Manrope', 'sans-serif'],
      },
      borderRadius: {
        card: '4px',
        pill: '2px',
      },
    },
  },
  plugins: [],
}
