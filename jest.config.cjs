module.exports = {
  transform: { "^.+\\.ts$": ["ts-jest", { useESM: false, tsconfig: { module: "CommonJS" } }] },
  testMatch: ["**/__tests__/**/*.test.js"],
  moduleNameMapper: { "^(\\.{1,2}/.*)\\.js$": "$1" },
  transformIgnorePatterns: [],
};
