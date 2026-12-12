module.exports = {
  testDir: ".",
  testMatch: "*.spec.cjs",
  timeout: 30000,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["json", { outputFile: "evidence/results.json" }]],
  outputDir: "evidence/test-results",
  use: { trace: "on", screenshot: "only-on-failure" },
};
