import { blenderDesktopLaunch } from "../../../../targets/three-d/hidden-window.js";
import { spawn } from "node:child_process";
const [,, script, ...rest] = process.argv;
const exe = "D:\\Blender 5.3\\blender.exe";
const args = ["--factory-startup", "--python-exit-code", "1", "--python", script, "--", ...rest];
const launch = blenderDesktopLaunch(exe, args, process.env);
const c = spawn(launch.executable, launch.args, { env: launch.env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
c.stdout.on("data", (d) => process.stdout.write(d));
let stderrBuf = "";
c.stderr.on("data", (d) => { stderrBuf += d.toString(); process.stderr.write(d); });
const timer = setTimeout(() => { try { c.kill(); } catch {} console.error("RUNNER_TIMEOUT"); process.exit(124); }, 900000);
c.on("exit", (code) => {
  clearTimeout(timer);
  let exitCode = code ?? 1;
  // Blender can exit 0 even after a Python error is printed; propagate the failure.
  if (exitCode === 0 && /Traceback \(most recent call last\)|Error: script failed/.test(stderrBuf)) exitCode = 1;
  console.log("RUNNER_EXIT", exitCode);
  process.exit(exitCode);
});
