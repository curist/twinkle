// A process that runs a program and has something to do afterwards, for exit.test.mjs. It says what is still open then, which would
// keep it from ending, and waits a little for whatever may still go on in the program.
//
//     node exit_host.mjs FOLDER_OF_RUNTIME PROGRAM_WASM ARGUMENT...
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const [runtime, programPath, ...args] = process.argv.slice(2);
const { run } = await import(pathToFileURL(`${runtime}/index.mjs`));

const turn = () => new Promise((resolve) => setImmediate(resolve));
// A pipe is in this list whether anybody reads from it or not.
const open = () => [
  ...process.getActiveResourcesInfo().filter((what) => what !== "Immediate"),
  ...(process.stdin._handle?.reading ? ["input"] : []),
];

process.stdin, process.stdout, process.stderr; // Node opens each when somebody asks for it first.
await turn();
const before = open();
const code = await run(readFileSync(programPath), { path: programPath, args });
for (let i = 0; i < 10; i++) await turn();
const left = open();
for (const what of before) if (left.includes(what)) left.splice(left.indexOf(what), 1);
process.stdout.write(`the host goes on after ${code}${left.length > 0 ? `, still open: ${left}` : ""}\n`);
process.exitCode = left.length > 0 ? 1 : 0;
if (left.length > 0) process.exit();
