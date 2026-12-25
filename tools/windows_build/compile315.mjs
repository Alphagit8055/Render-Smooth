import fs from "fs";
import path from "path";
import { Wasmer } from "/tmp/cpy315/node_modules/@wasmer/sdk/dist/node.js";

async function copyDir(sfs, hostDir, guestDir) {
  await sfs.mkdir(guestDir);
  for (const entry of fs.readdirSync(hostDir, { withFileTypes: true })) {
    const hp = path.join(hostDir, entry.name);
    const gp = guestDir + "/" + entry.name;
    if (entry.isDirectory()) await copyDir(sfs, hp, gp);
    else await sfs.writeFile(gp, new Uint8Array(fs.readFileSync(hp)));
  }
}

const jobs = JSON.parse(fs.readFileSync("/tmp/cpy315/compile_jobs.json", "utf8"));
const outDir = "/tmp/cpy315/compiled";
fs.mkdirSync(outDir, { recursive: true });

const w = await Wasmer.create();
const raw = new Uint8Array(fs.readFileSync("/tmp/cpy315/node_modules/@webpodjs/tool-cpython/bin/python.wasm"));
const sandbox = await w.sandboxes.create();
const pkg = await sandbox.installPackage(raw);
await sandbox.fs.mkdir("/workspace/lib");
await copyDir(sandbox.fs, "/tmp/cpy315/node_modules/@webpodjs/tool-cpython/lib/python3.15", "/workspace/lib/python3.15");
await sandbox.fs.writeFile("/workspace/lib/python315.zip", new Uint8Array(fs.readFileSync("/tmp/cpy315/node_modules/@webpodjs/tool-cpython/lib/python315.zip")));

for (const job of jobs) {
  const src = fs.readFileSync(job.src_path);
  await sandbox.fs.writeFile("/workspace/src.py", new Uint8Array(src));
  await sandbox.fs.writeFile("/workspace/meta.txt", new TextEncoder().encode(`${job.dest_name}\n${job.co_filename}\n${job.optimize}\n`));
  const py = `
import sys, marshal, importlib._bootstrap_external as ibe
dest_name, co_filename, opt_s = open('/workspace/meta.txt').read().splitlines()
opt = int(opt_s)
src = open('/workspace/src.py', 'rb').read()
assert ibe.MAGIC_NUMBER.hex() == '520e0d0a', ibe.MAGIC_NUMBER.hex()
co = compile(src, co_filename, 'exec', optimize=opt)
raw_m = marshal.dumps(co, 5)
open('/workspace/out.bin', 'wb').write(raw_m)
open('/workspace/log.txt', 'w').write(f'OK {dest_name} {len(raw_m)} {co.co_filename}')
`;
  await sandbox.fs.writeText("/workspace/run.py", py);
  const cmd = await sandbox.command(pkg, ["/workspace/run.py"], { env: { PYTHONHOME: "/workspace" } });
  const res = await cmd.run({ check: false });
  if (res.exitCode !== 0) {
    console.error("FAILED:", job.dest_name, new TextDecoder().decode(res.stderr.bytes), new TextDecoder().decode(res.stdout.bytes));
    process.exit(1);
  }
  const outBytes = await sandbox.fs.readFile("/workspace/out.bin");
  const logTxt = await sandbox.fs.readText("/workspace/log.txt");
  fs.writeFileSync(path.join(outDir, job.out_file), Buffer.from(outBytes));
  console.log(logTxt);
}
await w.shutdown();
