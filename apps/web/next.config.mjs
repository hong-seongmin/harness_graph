/** @type {import('next').NextConfig} */
const distDir = process.env.HARNESSGRAPH_NEXT_DIST_DIR;
const tsconfigPath = process.env.HARNESSGRAPH_NEXT_TSCONFIG_PATH;
const allowedDevOrigins = (process.env.HARNESSGRAPH_NEXT_ALLOWED_DEV_ORIGINS ?? "")
  .split(",")
  .map((origin) => origin.trim())
  .filter(Boolean);

const nextConfig = {
  reactStrictMode: true,
  ...(distDir ? { distDir } : {}),
  ...(tsconfigPath ? { typescript: { tsconfigPath } } : {}),
  ...(allowedDevOrigins.length ? { allowedDevOrigins } : {})
};

export default nextConfig;
