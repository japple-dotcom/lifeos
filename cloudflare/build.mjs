// Copies the phone app (../web) into public/app for the front door's "computer is off" fallback.
import { cpSync, mkdirSync, rmSync } from "node:fs";

rmSync("public", { recursive: true, force: true });
mkdirSync("public", { recursive: true });
cpSync("../web", "public/app", { recursive: true });
console.log("Copied the phone app into public/app");
