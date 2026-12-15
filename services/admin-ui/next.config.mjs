/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
  transpilePackages: ["@opencg/shared"],
  // forbidden() renders src/app/forbidden.tsx when the pipeline answers 403.
  experimental: { authInterrupts: true },
  // The page began life at /sandbox; links from then keep working.
  async redirects() {
    return [{ source: "/sandbox", destination: "/chat", permanent: true }];
  },
};

export default nextConfig;
