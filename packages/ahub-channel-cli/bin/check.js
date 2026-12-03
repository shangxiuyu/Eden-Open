#!/usr/bin/env node
import { main } from "../lib/cli.js";

await main(["list-profiles"]);
await main(["doctor", "--json"]);
