import { isDevEnvironment } from "@/lib/auth/config";

type Env = Record<string, string | undefined>;

/**
 * Test-only routes (`/e2e-fault`) answer only when both hold: the flag is
 * exactly "1", and the environment is `dev` or `test`. Unset means
 * `production`, so a forgotten setting can never expose them (design D10).
 */
export function testRoutesEnabled(env: Env = process.env): boolean {
  return env.OPENCG__ADMIN_UI__TEST_ROUTES === "1" && isDevEnvironment(env);
}
