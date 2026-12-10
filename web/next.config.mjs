/** @type {import('next').NextConfig} */
const config = {
  distDir: process.env.GAADIDESK_NEXT_DIST_DIR || ".next",
  poweredByHeader: false,
  devIndicators: false,
};

export default config;
