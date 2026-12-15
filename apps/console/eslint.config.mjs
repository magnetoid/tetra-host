import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    rules: {
      // `const { secret, ...rest } = x` is how a field is left out.
      "@typescript-eslint/no-unused-vars": ["warn", { ignoreRestSiblings: true }],
      // Next's compiler drops the space after a value when the text holds an entity:
      // "{name} isn&apos;t on" is shown as "Mailisn't on". So apostrophes are written plainly.
      "react/no-unescaped-entities": ["error", { forbid: [">", "}"] }],
      "no-restricted-syntax": ["error", {
        selector: "JSXText[raw=/&#?\\w+;/]",
        message: "Write the character itself. Next's compiler drops spaces in text with an entity.",
      }],
    },
  },
  {
    // A plugin must be removable, so nothing may lean on one: screens are found through the registry.
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["src/plugins/**"],
    rules: {
      "no-restricted-imports": ["error", {
        patterns: [{
          regex: "(^|/)plugins/(?!registry$)",
          message: "Only @/plugins/registry may be used outside a plugin's folder.",
        }],
      }],
    },
  },
  {
    files: ["src/plugins/*/**/*.{ts,tsx}"],
    rules: {
      "@typescript-eslint/no-restricted-imports": ["error", {
        patterns: [{
          regex: "^@/plugins/|^\\.\\./",
          message: "A plugin can't use the registry or another plugin. Types from the registry are fine.",
          allowTypeImports: true,
        }],
      }],
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    ".next-real/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);

export default eslintConfig;
