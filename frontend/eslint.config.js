// Lint run by CI. Deliberately narrow: rules that find real bugs. Widen it one rule at a time.
import globals from "globals";
import reactHooks from "eslint-plugin-react-hooks";

export default [
  { ignores: ["dist/**", "node_modules/**", "coverage/**", "public/**"] },
  {
    files: ["src/**/*.{js,jsx}"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: { ...globals.browser },
    },
    plugins: { "react-hooks": reactHooks },
    linterOptions: { reportUnusedDisableDirectives: "off" },
    rules: {
      // a hook called conditionally or in a loop: React mixes up component state (crashes or wrong data)
      "react-hooks/rules-of-hooks": "error",
      // stale-closure bugs; many existing deliberate omissions, so reported only for now
      "react-hooks/exhaustive-deps": "off",
      "no-undef": "error",
      "no-dupe-keys": "error",
      "no-unreachable": "error",
      "no-self-assign": "error",
      "no-dupe-else-if": "error",
      "no-unsafe-finally": "error",
      "use-isnan": "error",
      "valid-typeof": "error",
    },
  },
];
