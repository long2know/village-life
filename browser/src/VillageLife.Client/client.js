import { dotnet } from "./_framework/dotnet.js";

export async function startClient() {
  const runtime = await dotnet.withDiagnosticTracing(false).create();
  const exports = await runtime.getAssemblyExports(runtime.getConfig().mainAssemblyName);
  await runtime.runMain();
  const api = exports.VillageLife.Client.Client;
  return {
    api,
    now: () => api.ServerTime(performance.now()),
    remaining: deadline => api.SecondsLeft(deadline, performance.now()),
    unpack(data, width, height) {
      if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width < 1 || height < 1 ||
          width * height > 2048 * 2048) throw new Error("Invalid original sprite dimensions.");
      const result = api.DecodeFrame(new Uint8Array(data), width, height);
      const split = width * height * 4;
      // Retain just the compact mask after the texture has been uploaded.
      return { rgba: result.subarray(0, split), mask: result.slice(split) };
    },
  };
}
