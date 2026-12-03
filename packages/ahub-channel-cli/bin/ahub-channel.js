#!/usr/bin/env node
import { main } from "../lib/cli.js";

main(process.argv.slice(2)).catch((err) => {
  console.error(`ahub-channel: ${err?.message || err}`);
  process.exitCode = 1;
});
