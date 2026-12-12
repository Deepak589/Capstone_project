import { apiGet } from "@/lib/api";
import Checker from "./Checker";

// Blocks on the server: the session is checked before anything of the page is sent.
export const instant = false;

export default async function CheckPage() {
  await apiGet("/v1/auth/me");
  return <Checker />;
}
